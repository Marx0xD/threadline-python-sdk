from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import time_ns
from typing import Any, Iterator, TextIO

from opentelemetry import trace
from opentelemetry.propagate import extract
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.trace import INVALID_SPAN, Span, SpanKind, Status, StatusCode

from threadline.models import OtelSpanEventFields, OtelTraceEventFields


_request_otel_spans: ContextVar[list[OtelSpanEventFields] | None] = ContextVar(
    "threadline_request_otel_spans",
    default=None,
)


class ThreadlineTelemetry:
    def __init__(
        self,
        *,
        enabled: bool = True,
        setup_provider: bool = False,
        service_name: str,
        environment: str,
        sdk_name: str = "threadline-python-sdk",
        sdk_version: str = "0.1.0",
        console_exporter_enabled: bool = False,
        otel_output_file: str | None = None,
    ):
        self.service_name = service_name
        self.environment = environment
        self.sdk_name = sdk_name
        self.sdk_version = sdk_version
        self.enabled = enabled
        self.setup_provider = setup_provider
        self.console_exporter_enabled = console_exporter_enabled
        self.otel_output_file = otel_output_file

        self.provider: TracerProvider | None = None
        self.tracer = trace.get_tracer(self.sdk_name, self.sdk_version)

        self._otel_file_handle: TextIO | None = None

    def begin_request_span_group(self):
        if not self.enabled:
            return None

        return _request_otel_spans.set([])

    def end_request_span_group(self, token) -> None:
        if token is None:
            return

        _request_otel_spans.reset(token)

    def get_current_request_spans(self) -> list[OtelSpanEventFields] | None:
        if not self.enabled:
            return None

        return _request_otel_spans.get()

    def setup(self) -> None:
        if not self.enabled:
            return

        if not self.setup_provider:
            self.tracer = trace.get_tracer(self.sdk_name, self.sdk_version)
            return

        resource = Resource.create(
            {
                "service.name": self.service_name,
                "deployment.environment": self.environment,
                "threadline.sdk.name": self.sdk_name,
                "threadline.sdk.version": self.sdk_version,
            }
        )

        provider = TracerProvider(resource=resource)

        if self.console_exporter_enabled:
            exporter = self._build_console_exporter()
            provider.add_span_processor(BatchSpanProcessor(exporter))

        trace.set_tracer_provider(provider)

        self.provider = provider
        self.tracer = trace.get_tracer(self.sdk_name, self.sdk_version)

    def _build_console_exporter(self) -> ConsoleSpanExporter:
        if self.otel_output_file is None:
            return ConsoleSpanExporter()

        output_path = Path(self.otel_output_file)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        self._otel_file_handle = output_path.open("a", encoding="utf-8")

        return ConsoleSpanExporter(out=self._otel_file_handle)

    @contextmanager
    def start_http_server_span(
        self,
        *,
        method: str,
        route: str,
        url: str,
        carrier: Mapping[str, str] | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[Span]:
        if not self.enabled:
            yield INVALID_SPAN
            return

        attrs = {
            "http.request.method": method,
            "http.route": route,
            "url.full": url,
            "threadline.span.kind": "http.server",
        }

        context = extract(carrier) if carrier is not None else None

        if attributes:
            attrs.update(attributes)

        span_name = f"{method} {route}"
        with self.tracer.start_as_current_span(
            span_name,
            kind=SpanKind.SERVER,
            attributes=attrs,
            context=context,
        ) as span:
            yield span

    @contextmanager
    def start_user_function_span(
        self,
        *,
        name: str,
        file_path: str,
        line_number: int,
        function_name: str,
        module_name: str,
        operation_id: str,
        parent_operation_id: str | None = None,
        request_spans: list[OtelSpanEventFields] | None = None,
    ) -> Iterator[Span]:
        if not self.enabled:
            yield INVALID_SPAN
            return

        attrs = {
            "threadline.span.kind": "user.function",
            "code.filepath": file_path,
            "code.lineno": line_number,
            "code.function": function_name,
            "code.module": module_name,
            "threadline.auto_trace": True,
            "threadline.operation_id": operation_id,
        }
        if parent_operation_id is not None:
            attrs["threadline.parent_operation_id"] = parent_operation_id

        start_time_ns = time_ns()
        parent_span_id = self._current_span_id()

        if request_spans is None:
            request_spans = _request_otel_spans.get()

        with self.tracer.start_as_current_span(
            name,
            kind=SpanKind.INTERNAL,
            attributes=attrs,
        ) as span:
            try:
                yield span
            finally:
                end_time_ns = time_ns()
                self._record_request_span(
                    operation_id=operation_id,
                    span=span,
                    name=name,
                    kind="INTERNAL",
                    attributes=attrs,
                    start_time_ns=start_time_ns,
                    end_time_ns=end_time_ns,
                    parent_span_id=parent_span_id,
                    parent_operation_id=parent_operation_id,
                    request_spans=request_spans,
                )

    def get_request_otel_metadata(
        self,
        *,
        request_span: Span | None = None,
        request_span_name: str | None = None,
        request_span_attributes: dict[str, Any] | None = None,
        request_span_start_time_ns: int | None = None,
        request_span_end_time_ns: int | None = None,
        operation_id: str | None = None,
        parent_operation_id: str | None = None,
    ) -> OtelTraceEventFields | None:
        if not self.enabled:
            return None

        trace_context = self.get_current_trace_context()
        spans = _request_otel_spans.get() or []
        request_span_snapshot: OtelSpanEventFields | None = None

        if request_span is not None:
            request_span_snapshot = self._span_snapshot(
                span=request_span,
                name=request_span_name,
                operation_id=operation_id,
                kind="SERVER",
                attributes=request_span_attributes or {},
                start_time_ns=request_span_start_time_ns,
                end_time_ns=request_span_end_time_ns,
                parent_span_id=self._parent_span_id(request_span),
                parent_operation_id=parent_operation_id,
            )

        return OtelTraceEventFields(
            trace_id=trace_context["trace_id"],
            spans=list(spans),
            request_span=request_span_snapshot,
        )

    def get_current_trace_context(self) -> dict[str, str | None]:
        if not self.enabled:
            return {"trace_id": None, "span_id": None}

        span = trace.get_current_span()
        span_context = span.get_span_context()

        if not span_context or not span_context.is_valid:
            return {"trace_id": None, "span_id": None}

        return {
            "trace_id": format(span_context.trace_id, "032x"),
            "span_id": format(span_context.span_id, "016x"),
        }

    def mark_span_error(self, span: Span, exc: Exception) -> None:
        if not self.enabled:
            return

        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, str(exc)))

    def mark_http_span_status(self, span: Span, status_code: int) -> None:
        if not self.enabled:
            return

        if status_code >= 500:
            span.set_status(Status(StatusCode.ERROR, f"HTTP {status_code}"))

    def _current_span_id(self) -> str | None:
        if not self.enabled:
            return None

        span_context = trace.get_current_span().get_span_context()

        if not span_context or not span_context.is_valid:
            return None

        return format(span_context.span_id, "016x")

    def _parent_span_id(self, span: Span) -> str | None:
        if not self.enabled:
            return None

        parent_context = getattr(span, "parent", None)

        if not parent_context or not parent_context.is_valid:
            return None

        return format(parent_context.span_id, "016x")

    def _record_request_span(
        self,
        *,
        span: Span,
        name: str,
        kind: str,
        attributes: dict[str, Any],
        start_time_ns: int,
        end_time_ns: int,
        parent_span_id: str | None,
        operation_id: str,
        parent_operation_id: str | None = None,
        request_spans: list[OtelSpanEventFields] | None = None,
    ) -> None:
        if not self.enabled:
            return

        if request_spans is None:
            return

        request_spans.append(
            self._span_snapshot(
                operation_id=operation_id,
                span=span,
                name=name,
                kind=kind,
                attributes=attributes,
                start_time_ns=start_time_ns,
                end_time_ns=end_time_ns,
                parent_span_id=parent_span_id,
                parent_operation_id=parent_operation_id,
            )
        )

    def _span_snapshot(
        self,
        *,
        span: Span,
        name: str | None,
        kind: str,
        attributes: dict[str, Any],
        start_time_ns: int | None = None,
        end_time_ns: int | None = None,
        parent_span_id: str | None = None,
        operation_id: str | None = None,
        parent_operation_id: str | None = None,
    ) -> OtelSpanEventFields:
        span_context = span.get_span_context()
        status = getattr(span, "status", None)
        status_code = getattr(getattr(status, "status_code", None), "name", None)
        status_description = getattr(status, "description", None)

        snapshot = OtelSpanEventFields(
            name=name,
            trace_id=(
                format(span_context.trace_id, "032x")
                if span_context and span_context.is_valid
                else None
            ),
            span_id=(
                format(span_context.span_id, "016x")
                if span_context and span_context.is_valid
                else None
            ),
            parent_span_id=parent_span_id,
            kind=kind,
            status_code=status_code,
            status_description=status_description,
            attributes=attributes,
            operation_id=operation_id,
            parent_operation_id=parent_operation_id,
        )

        if start_time_ns is not None:
            snapshot.start_time_unix_nano = start_time_ns

        if end_time_ns is not None:
            snapshot.end_time_unix_nano = end_time_ns

        if start_time_ns is not None and end_time_ns is not None:
            snapshot.duration_ms = (end_time_ns - start_time_ns) / 1_000_000

        return snapshot

    def shutdown(self) -> None:
        if self.provider is not None:
            self.provider.shutdown()
            self.provider = None

        if self._otel_file_handle is not None:
            self._otel_file_handle.close()
            self._otel_file_handle = None
