from __future__ import annotations

from typing import Any, Callable

from threadline.context import get_correlation_id, get_flow_id, get_operation_id

from .base import InstrumentationBase


class HttpxInstrumentation(InstrumentationBase):
    name = "httpx"

    def __init__(
        self,
        *,
        correlation_header: str = "X-Correlation-ID",
        overwrite_existing_header: bool = False,
        parent_flow_header: str = "X-Parent-Flow-ID",
        parent_operation_header: str = "X-Parent-Operation-ID",
    ):
        super().__init__(
            correlation_header=correlation_header,
            overwrite_existing_header=overwrite_existing_header,
        )
        self.parent_flow_header = parent_flow_header
        self.parent_operation_header = parent_operation_header
        self._httpx: Any | None = None
        self._original_client_init: Callable[..., Any] | None = None
        self._original_async_client_init: Callable[..., Any] | None = None

    def _install(self) -> None:
        try:
            import httpx
        except ImportError as exc:
            raise RuntimeError(
                "httpx instrumentation requires the httpx package to be installed"
            ) from exc

        self._httpx = httpx
        self._original_client_init = httpx.Client.__init__
        self._original_async_client_init = httpx.AsyncClient.__init__
        instrumentation = self

        def patched_client_init(client_self, *args, **kwargs):
            kwargs["event_hooks"] = instrumentation._with_request_hook(
                kwargs.get("event_hooks"),
                instrumentation._inject_headers,
            )
            return instrumentation._original_client_init(client_self, *args, **kwargs)

        def patched_async_client_init(client_self, *args, **kwargs):
            kwargs["event_hooks"] = instrumentation._with_request_hook(
                kwargs.get("event_hooks"),
                instrumentation._async_inject_headers,
            )
            return instrumentation._original_async_client_init(
                client_self,
                *args,
                **kwargs,
            )

        httpx.Client.__init__ = patched_client_init
        httpx.AsyncClient.__init__ = patched_async_client_init

    def _uninstall(self) -> None:
        if self._httpx is None:
            return

        if self._original_client_init is not None:
            self._httpx.Client.__init__ = self._original_client_init

        if self._original_async_client_init is not None:
            self._httpx.AsyncClient.__init__ = self._original_async_client_init

        self._httpx = None
        self._original_client_init = None
        self._original_async_client_init = None

    def _with_request_hook(
        self,
        event_hooks: dict[str, list[Callable[..., Any]]] | None,
        hook: Callable[..., Any],
    ) -> dict[str, list[Callable[..., Any]]]:
        hooks = {key: list(value) for key, value in (event_hooks or {}).items()}
        hooks["request"] = [hook, *hooks.get("request", [])]
        return hooks

    def _inject_headers(self, request: Any) -> None:
        self._set_correlation_header(request.headers)
        self._set_parent_flow_header(request.headers)
        self._set_parent_operation_header(request.headers)

    async def _async_inject_headers(self, request: Any) -> None:
        self._set_correlation_header(request.headers)
        self._set_parent_flow_header(request.headers)
        self._set_parent_operation_header(request.headers)

    def _set_correlation_header(self, headers: Any) -> None:
        correlation_id = get_correlation_id()

        if correlation_id is None:
            return

        if not self.overwrite_existing_header and self.correlation_header in headers:
            return

        headers[self.correlation_header] = correlation_id

    def _set_parent_flow_header(self, headers: Any) -> None:
        flow_id = get_flow_id()

        if flow_id is None:
            return

        if not self.overwrite_existing_header and self.parent_flow_header in headers:
            return

        headers[self.parent_flow_header] = flow_id

    def _set_parent_operation_header(self, headers: Any) -> None:
        operation_id = get_operation_id()

        if operation_id is None:
            return

        if (
            not self.overwrite_existing_header
            and self.parent_operation_header in headers
        ):
            return

        headers[self.parent_operation_header] = operation_id

httpInstrumentation = HttpxInstrumentation
