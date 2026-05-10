from __future__ import annotations

from time import time_ns
from uuid import uuid4
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from threadline.integrations.utils.get_expected_body_schema import get_expected_body_schema

from ...client import Threadline
from ...context import (
    reset_correlation_id,
    reset_flow_id,
    set_correlation_id,
    set_flow_id,
)
from ...models import (
    ClientAddress,
    EventErrorInfo,
    HttpRequestEventFields,
)


async def _maybe_json_body(request: Request) -> Any | None:
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" not in content_type and "+json" not in content_type:
        return None

    content_length = request.headers.get("content-length")
    if content_length == "0":
        return None

    try:
        return await request.json()
    except Exception:
        return None


def _client_address(request: Request) -> ClientAddress | None:
    if request.client is None:
        return None

    return ClientAddress(host=request.client.host, port=request.client.port)


def _request_event_fields(request: Request, body: Any | None) -> HttpRequestEventFields:
    return HttpRequestEventFields(
        method=request.method,
        url=str(request.url),
        params=dict(request.query_params),
        headers=dict(request.headers),
        cookies=request.cookies,
        body=body,
        client_address=_client_address(request),
    )


def _http_metadata(
    threadline: Threadline,
    *,
    method: str,
    status_code: int | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "method": method,
    }

    if status_code is not None:
        metadata["status_code"] = status_code

    return metadata


def _http_span_attributes(
    *,
    method: str,
    route: str,
    url: str,
    correlation_id: str,
    flow_id: str,
    status_code: int | None = None,
) -> dict[str, Any]:
    attributes: dict[str, Any] = {
        "http.request.method": method,
        "http.route": route,
        "url.full": url,
        "threadline.correlation_id": correlation_id,
        "threadline.flow_id": flow_id,
        "threadline.span.kind": "http.server",
    }

    if status_code is not None:
        attributes["http.response.status_code"] = status_code

    return attributes


class ThreadlineMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        threadline: Threadline,
        correlation_header: str = "X-Correlation-ID",
    ):
        super().__init__(app)
        self.threadline = threadline
        self.correlation_header = correlation_header

    async def dispatch(self, request: Request, call_next) -> Response:
        raw_payload_data = await _maybe_json_body(request)
        request_fields = _request_event_fields(request, raw_payload_data)

        correlation_id = request.headers.get(self.correlation_header) or f"corr_{uuid4().hex}"
        flow_id = f"flow_{uuid4().hex}"

        correlation_token = set_correlation_id(correlation_id)
        flow_token = set_flow_id(flow_id)

        # This enables automatic user-code tracing only for this request flow.
        trace_token = None
        if self.threadline.auto_tracer is not None:
            trace_token = self.threadline.auto_tracer.enable_for_current_flow()
        otel_group_token = self.threadline.telemetry.begin_request_span_group()

        route = request.url.path
        method = request.method
        url = str(request.url)

        try:
            http_span_attributes = _http_span_attributes(
                method=method,
                route=route,
                url=url,
                correlation_id=correlation_id,
                flow_id=flow_id,
            )

            # This is the root OTel span for the endpoint lifecycle.
            http_span_start_time_ns = time_ns()
            with self.threadline.telemetry.start_http_server_span(
                method=method,
                route=route,
                url=url,
                carrier=request.headers,
                attributes=http_span_attributes,
            ) as span:
                self.threadline.emit(
                    event_kind="http.request.started",
                    status="started",
                    route=route,
                    transport="http",
                    request=request_fields,
                    otel=self.threadline.telemetry.get_request_otel_metadata(),
                    metadata=_http_metadata(
                        self.threadline,
                        method=method,
                    ),
                )

                try:
                    response = await call_next(request)

                    span.set_attribute("http.response.status_code", response.status_code)
                    self.threadline.telemetry.mark_http_span_status(
                        span,
                        response.status_code,
                    )
                    completed_span_attributes = dict(http_span_attributes)
                    completed_span_attributes["http.response.status_code"] = (
                        response.status_code
                    )

                    expected_body_schema = get_expected_body_schema(request)

                    request_fields.expected_body_schema = expected_body_schema
                    http_span_end_time_ns = time_ns()
                    otel_metadata = self.threadline.telemetry.get_request_otel_metadata(
                        request_span=span,
                        request_span_name=f"{method} {route}",
                        request_span_attributes=completed_span_attributes,
                        request_span_start_time_ns=http_span_start_time_ns,
                        request_span_end_time_ns=http_span_end_time_ns,
                    )

                    self.threadline.emit(
                        event_kind="http.request.completed",
                        status="completed",
                        route=route,
                        transport="http",
                        request=request_fields,
                        otel=otel_metadata,
                        metadata=_http_metadata(
                            self.threadline,
                            method=method,
                            status_code=response.status_code,
                        ),
                    )

                    response.headers[self.correlation_header] = correlation_id
                    return response

                except Exception as exc:
                    self.threadline.telemetry.mark_span_error(span, exc)
                    http_span_end_time_ns = time_ns()
                    failed_otel_metadata = self.threadline.telemetry.get_request_otel_metadata(
                        request_span=span,
                        request_span_name=f"{method} {route}",
                        request_span_attributes=http_span_attributes,
                        request_span_start_time_ns=http_span_start_time_ns,
                        request_span_end_time_ns=http_span_end_time_ns,
                    )

                    self.threadline.emit(
                        event_kind="http.request.failed",
                        status="failed",
                        route=route,
                        transport="http",
                        request=request_fields,
                        otel=failed_otel_metadata,
                        metadata=_http_metadata(
                            self.threadline,
                            method=method,
                        ),
                        error=EventErrorInfo(
                            type=type(exc).__name__,
                            message=str(exc),
                        ),
                    )
                    raise

        finally:
            self.threadline.telemetry.end_request_span_group(otel_group_token)
            if self.threadline.auto_tracer is not None and trace_token is not None:
                self.threadline.auto_tracer.disable_for_current_flow(trace_token)
            reset_correlation_id(correlation_token)
            reset_flow_id(flow_token)
