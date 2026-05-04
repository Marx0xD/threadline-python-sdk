from __future__ import annotations

import os
import sysconfig
import sys
import threading
from contextvars import ContextVar
from pathlib import Path
from types import FrameType
from typing import Any

from threadline.telemetry.otel import ThreadlineTelemetry


_auto_trace_enabled: ContextVar[bool] = ContextVar(
    "threadline_auto_trace_enabled",
    default=False,
)

_auto_trace_depth: ContextVar[int] = ContextVar(
    "threadline_auto_trace_depth",
    default=0,
)

_NOISY_FUNCTION_NAMES = {
    "__instancecheck__",
    "__subclasscheck__",
    "__getattr__",
    "__getattribute__",
    "__setattr__",
    "__init_subclass__",
    "__class_getitem__",
}

_BLOCKED_PACKAGE_PARTS = {
    ".venv",
    "venv",
    "site-packages",
    "dist-packages",
    "opentelemetry",
    "starlette",
    "fastapi",
    "anyio",
    "asyncio",
    "pydantic",
    "importlib",
}


class UserCodeAutoTracer:
    def __init__(
        self,
        *,
        telemetry: ThreadlineTelemetry,
        project_root: str | None = None,
        include_paths: list[str] | None = None,
        exclude_paths: list[str] | None = None,
        max_depth: int = 25,
    ):
        self.telemetry = telemetry
        self.project_root = self._normalize_path(project_root or os.getcwd())
        self.include_paths = self._normalize_paths(include_paths)
        self.exclude_paths = self._normalize_paths(exclude_paths)
        self.max_depth = max_depth
        self._installed = False
        self._active_spans: dict[int, Any] = {}
        self._threadline_root = self._normalize_path(
            str(Path(__file__).resolve().parents[1])
        )
        self._stdlib_roots = self._get_stdlib_roots()

    def install(self) -> None:
        if self._installed:
            return

        sys.settrace(self._trace)
        threading.settrace(self._trace)
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return

        sys.settrace(None)
        threading.settrace(None)
        self._installed = False

    def enable_for_current_flow(self):
        return _auto_trace_enabled.set(True)

    def disable_for_current_flow(self, token) -> None:
        _auto_trace_enabled.reset(token)

    def _normalize_path(self, path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def _normalize_paths(self, paths: list[str] | None) -> list[str]:
        return [self._normalize_path(path) for path in paths or []]

    def _get_stdlib_roots(self) -> list[str]:
        roots: set[str] = set()

        for key in ("stdlib", "platstdlib"):
            path = sysconfig.get_paths().get(key)
            if path:
                roots.add(self._normalize_path(path))

        for path in (sys.base_prefix, sys.base_exec_prefix, sys.prefix, sys.exec_prefix):
            if path:
                roots.add(self._normalize_path(path))

        return sorted(roots, key=len, reverse=True)

    def _is_under_path(self, filename: str, root: str) -> bool:
        try:
            return os.path.commonpath([filename, root]) == root
        except ValueError:
            return False

    def _is_under_any_path(self, filename: str, roots: list[str]) -> bool:
        return any(self._is_under_path(filename, root) for root in roots)

    def _has_blocked_path_part(self, filename: str) -> bool:
        parts = {part.lower() for part in Path(filename).parts}

        if parts.intersection(_BLOCKED_PACKAGE_PARTS):
            return True

        lowered = filename.lower()
        return any(
            blocked in lowered
            for blocked in (
                f"{os.sep}site-packages{os.sep}",
                f"{os.sep}dist-packages{os.sep}",
            )
        )

    def _should_trace_frame(self, frame: FrameType) -> bool:
        if not _auto_trace_enabled.get():
            return False

        raw_filename = frame.f_code.co_filename

        if raw_filename.startswith("<"):
            return False

        filename_path = Path(raw_filename)

        if filename_path.suffix != ".py":
            return False

        if not filename_path.is_file():
            return False

        function_name = frame.f_code.co_name

        if function_name.startswith("<") or function_name in _NOISY_FUNCTION_NAMES:
            return False

        filename = self._normalize_path(raw_filename)

        if self._is_under_any_path(filename, self.exclude_paths):
            return False

        if self._is_under_path(filename, self._threadline_root):
            return False

        if self._has_blocked_path_part(filename):
            return False

        if self._is_under_any_path(filename, self._stdlib_roots):
            return False

        if self.include_paths:
            return self._is_under_any_path(filename, self.include_paths)

        if not self._is_under_path(filename, self.project_root):
            return False

        return True

    def _span_name_for_frame(self, frame: FrameType) -> str:
        module_name = frame.f_globals.get("__name__", "unknown")
        function_name = frame.f_code.co_name
        return f"{module_name}.{function_name}"

    def _start_span_for_frame(self, frame: FrameType) -> None:
        span_name = self._span_name_for_frame(frame)
        module_name = frame.f_globals.get("__name__", "unknown")
        function_name = frame.f_code.co_name

        span_cm = self.telemetry.start_user_function_span(
            name=span_name,
            file_path=frame.f_code.co_filename,
            line_number=frame.f_code.co_firstlineno,
            function_name=function_name,
            module_name=module_name,
        )

        span = span_cm.__enter__()
        self._active_spans[id(frame)] = {
            "cm": span_cm,
            "span": span,
            "exc": None,
        }

    def _finish_span_for_frame(self, frame: FrameType) -> None:
        active = self._active_spans.pop(id(frame), None)

        if not active:
            return

        exc_info = active.get("exc")

        if exc_info:
            active["cm"].__exit__(*exc_info)
        else:
            active["cm"].__exit__(None, None, None)

        depth = _auto_trace_depth.get()
        if depth > 0:
            _auto_trace_depth.set(depth - 1)

    def _trace(self, frame: FrameType, event: str, arg: Any):
        if event == "call":
            if not self._should_trace_frame(frame):
                return self._trace

            depth = _auto_trace_depth.get()

            if depth >= self.max_depth:
                return self._trace

            _auto_trace_depth.set(depth + 1)
            try:
                self._start_span_for_frame(frame)
            except Exception:
                _auto_trace_depth.set(depth)
                raise

            return self._trace

        if event == "exception":
            active = self._active_spans.get(id(frame))
            if active:
                exc_type, exc_value, traceback = arg
                if isinstance(exc_value, Exception):
                    self.telemetry.mark_span_error(active["span"], exc_value)
                    active["exc"] = (exc_type, exc_value, traceback)

            return self._trace

        if event == "return":
            self._finish_span_for_frame(frame)

            return self._trace

        return self._trace
