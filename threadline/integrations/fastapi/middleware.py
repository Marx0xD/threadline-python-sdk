from __future__ import annotations

import json
import logging
import traceback
from time import time_ns
from typing import Any
from uuid import uuid4

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.context import (
    finish_database_collection,
    start_database_collection,
)
from threadline.integrations.db.models import DatabaseEventKind, DatabaseTelemetry
from threadline.integrations.utils.get_expected_body_schema import get_expected_body_schema

from ...client import Threadline
from ...config import RequestCaptureConfig
from ...context import (
    reset_correlation_id,
    reset_flow_id,
    reset_operation_id,
    reset_parent_flow_id,
    reset_parent_operation_id,
    set_correlation_id,
    set_flow_id,
    set_operation_id,
    set_parent_flow_id,
    set_parent_operation_id,
)
from ...models import (
    ClientAddress,
    EventErrorInfo,
    HttpRequestEventFields,
)
from ...sanitization import RequestSanitizer, TRUNCATED


logger = logging.getLogger(__name__)


async def _maybe_json_body(
    request: Request,
    capture_config: RequestCaptureConfig,
    sanitizer: RequestSanitizer,
) -> Any | None:
    if not capture_config.capture_body:
        return None

    content_type = request.headers.get("content-type", "").lower()
    if "application/json" not in content_type and "+json" not in content_type:
        return None

    content_length = request.headers.get("content-length")
    if content_length == "0":
        return None

    if content_length is not None:
        try:
            if int(content_length) > capture_config.max_body_bytes:
                return None
        except ValueError:
            return None

    try:
        raw_body = await request.body()
    except Exception:
        return None

    if not raw_body or len(raw_body) > capture_config.max_body_bytes:
        return None

    try:
        body = json.loads(raw_body)
    except Exception:
        return None

    try:
        sanitized_body = sanitizer.sanitize_body(body)
        serialized_size = len(
            json.dumps(sanitized_body, separators=(",", ":")).encode("utf-8")
        )
    except Exception:
        return None

    if serialized_size > capture_config.max_body_bytes:
        return TRUNCATED
    return sanitized_body


def _client_address(request: Request) -> ClientAddress | None:
    if request.client is None:
        return None

    return ClientAddress(host=request.client.host, port=request.client.port)


def _request_event_fields(
    request: Request,
    body: Any | None,
    sanitizer: RequestSanitizer,
) -> HttpRequestEventFields:
    return HttpRequestEventFields(
        method=request.method,
        url=sanitizer.sanitize_url(str(request.url)),
        params=sanitizer.sanitize_params(dict(request.query_params)),
        headers=sanitizer.sanitize_headers(request.headers),
        cookies=sanitizer.sanitize_cookies(request.cookies),
        body=body,
        client_address=_client_address(request),
    )


def _format_exception_stack(exc: Exception, max_chars: int) -> str | None:
    try:
        stack = "".join(
            traceback.TracebackException.from_exception(
                exc,
                capture_locals=False,
            ).format(chain=True)
        )
    except Exception:
        return None

    if len(stack) <= max_chars:
        return stack

    marker = "[traceback truncated]\n"
    if max_chars <= len(marker):
        return stack[-max_chars:]
    return f"{marker}{stack[-(max_chars - len(marker)):]}"


def _exception_message(exc: Exception) -> str:
    try:
        return str(exc)
    except Exception:
        return type(exc).__name__


def _log_capture_failure(exc: Exception) -> None:
    logger.warning(
        "Threadline request telemetry capture failed (%s)",
        type(exc).__name__,
    )


def _emit_safely(threadline: Threadline, **event: Any) -> None:
    try:
        threadline.emit(**event)
    except Exception as exc:
        _log_capture_failure(exc)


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
    operation_id: str | None = None,
    parent_flow_id: str | None = None,
    parent_operation_id: str | None = None,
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

    if parent_flow_id is not None:
        attributes["threadline.parent_flow_id"] = parent_flow_id

    if parent_operation_id is not None:
        attributes["threadline.parent_operation_id"] = parent_operation_id

    if operation_id is not None:
        attributes["threadline.operation_id"] = operation_id

    if status_code is not None:
        attributes["http.response.status_code"] = status_code

    return attributes


def _emit_db_summary(
    threadline: Threadline,
    *,
    db_token,
    route: str,
    transport: str,
    database_config: DatabaseTelemetryConfig,
    operation_id: str,
    parent_operation_id: str | None,
) -> None:
    try:
        summary = finish_database_collection(db_token)
        if summary is None or summary.query_count == 0:
            return

        _emit_safely(
            threadline,
            event_kind=DatabaseEventKind.SUMMARY_COMPLETED.value,
            status="completed",
            operation_id=operation_id,
            parent_operation_id=parent_operation_id,
            route=route,
            transport=transport,
            database=DatabaseTelemetry(
                mode=database_config.mode,
                summary=summary,
            ),
        )
    except Exception as exc:
        _log_capture_failure(exc)


class ThreadlineMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        threadline: Threadline,
        correlation_header: str = "X-Correlation-ID",
        parent_flow_header: str = "X-Parent-Flow-ID",
        parent_operation_header: str = "X-Parent-Operation-ID",
        database_telemetry_config: DatabaseTelemetryConfig | None = None,
        request_capture_config: RequestCaptureConfig | None = None,
    ):
        super().__init__(app)
        self.threadline = threadline
        self.correlation_header = correlation_header
        self.parent_flow_header = parent_flow_header
        self.parent_operation_header = parent_operation_header
        self.database_telemetry_config = database_telemetry_config
        self.request_capture_config = (
            request_capture_config
            if request_capture_config is not None
            else threadline.settings.request_capture
        )
        self.request_sanitizer = RequestSanitizer(self.request_capture_config)

    async def dispatch(self, request: Request, call_next) -> Response:
        try:
            raw_payload_data = await _maybe_json_body(
                request,
                self.request_capture_config,
                self.request_sanitizer,
            )
            request_fields = _request_event_fields(
                request,
                raw_payload_data,
                self.request_sanitizer,
            )
        except Exception as exc:
            _log_capture_failure(exc)
            request_fields = HttpRequestEventFields(method=request.method)
        parent_flow_id = request.headers.get(self.parent_flow_header)
        parent_operation_id = request.headers.get(self.parent_operation_header)
        correlation_id = request.headers.get(self.correlation_header) or f"corr_{uuid4().hex}"
        flow_id = f"flow_{uuid4().hex}"
        operation_id = f"op_{uuid4().hex}"
        correlation_token = set_correlation_id(correlation_id)
        flow_token = set_flow_id(flow_id)

        parent_flow_token = set_parent_flow_id(parent_flow_id)
        operation_token = set_operation_id(operation_id)
        parent_operation_token = set_parent_operation_id(parent_operation_id)
        # This enables automatic user-code tracing only for this request flow.
        trace_token = None
        if self.threadline.auto_tracer is not None:
            trace_token = self.threadline.auto_tracer.enable_for_current_flow()
        otel_group_token = self.threadline.telemetry.begin_request_span_group()
        db_collection_token = None
        if (
            self.database_telemetry_config is not None
            and self.database_telemetry_config.enabled
        ):
            db_collection_token = start_database_collection(
                self.database_telemetry_config
            )

        route = request.url.path
        method = request.method
        if request_fields.url is not None:
            url = request_fields.url
        else:
            try:
                url = self.request_sanitizer.sanitize_url(str(request.url))
            except Exception as exc:
                _log_capture_failure(exc)
                url = route

        try:
            http_span_attributes = _http_span_attributes(
                method=method,
                route=route,
                url=url,
                correlation_id=correlation_id,
                flow_id=flow_id,
                operation_id=operation_id,
                parent_flow_id=parent_flow_id,
                parent_operation_id=parent_operation_id,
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
                try:
                    started_otel_metadata = (
                        self.threadline.telemetry.get_request_otel_metadata()
                    )
                except Exception as exc:
                    _log_capture_failure(exc)
                    started_otel_metadata = None

                _emit_safely(
                    self.threadline,
                    event_kind="http.request.started",
                    status="started",
                    operation_id=operation_id,
                    parent_operation_id=parent_operation_id,
                    route=route,
                    transport="http",
                    request=request_fields,
                    otel=started_otel_metadata,
                    metadata=_http_metadata(
                        self.threadline,
                        method=method,
                    ),
                )

                try:
                    response = await call_next(request)

                except Exception as exc:
                    try:
                        self.threadline.telemetry.mark_span_error(span, exc)
                    except Exception as capture_exc:
                        _log_capture_failure(capture_exc)

                    try:
                        http_span_end_time_ns = time_ns()
                        failed_otel_metadata = (
                            self.threadline.telemetry.get_request_otel_metadata(
                                request_span=span,
                                request_span_name=f"{method} {route}",
                                request_span_attributes=http_span_attributes,
                                request_span_start_time_ns=http_span_start_time_ns,
                                request_span_end_time_ns=http_span_end_time_ns,
                                operation_id=operation_id,
                                parent_operation_id=parent_operation_id,
                            )
                        )
                    except Exception as capture_exc:
                        _log_capture_failure(capture_exc)
                        failed_otel_metadata = None

                    _emit_safely(
                        self.threadline,
                        event_kind="http.request.failed",
                        operation_id=operation_id,
                        parent_operation_id=parent_operation_id,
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
                            message=_exception_message(exc),
                            stack=_format_exception_stack(
                                exc,
                                self.request_capture_config.max_traceback_chars,
                            ),
                        ),
                    )
                    if db_collection_token is not None:
                        try:
                            _emit_db_summary(
                                self.threadline,
                                db_token=db_collection_token,
                                route=route,
                                transport="http",
                                database_config=self.database_telemetry_config,
                                operation_id=operation_id,
                                parent_operation_id=parent_operation_id,
                            )
                            db_collection_token = None
                        except Exception as capture_exc:
                            _log_capture_failure(capture_exc)
                    raise

                completed_span_attributes = dict(http_span_attributes)
                completed_span_attributes["http.response.status_code"] = (
                    response.status_code
                )

                try:
                    span.set_attribute(
                        "http.response.status_code",
                        response.status_code,
                    )
                except Exception as exc:
                    _log_capture_failure(exc)

                try:
                    self.threadline.telemetry.mark_http_span_status(
                        span,
                        response.status_code,
                    )
                except Exception as exc:
                    _log_capture_failure(exc)

                try:
                    request_fields.expected_body_schema = get_expected_body_schema(
                        request
                    )
                except Exception as exc:
                    _log_capture_failure(exc)

                try:
                    http_span_end_time_ns = time_ns()
                    otel_metadata = self.threadline.telemetry.get_request_otel_metadata(
                        request_span=span,
                        operation_id=operation_id,
                        parent_operation_id=parent_operation_id,
                        request_span_name=f"{method} {route}",
                        request_span_attributes=completed_span_attributes,
                        request_span_start_time_ns=http_span_start_time_ns,
                        request_span_end_time_ns=http_span_end_time_ns,
                    )
                except Exception as exc:
                    _log_capture_failure(exc)
                    otel_metadata = None

                _emit_safely(
                    self.threadline,
                    event_kind="http.request.completed",
                    status="completed",
                    operation_id=operation_id,
                    parent_operation_id=parent_operation_id,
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
                if db_collection_token is not None:
                    try:
                        _emit_db_summary(
                            self.threadline,
                            db_token=db_collection_token,
                            route=route,
                            transport="http",
                            database_config=self.database_telemetry_config,
                            operation_id=operation_id,
                            parent_operation_id=parent_operation_id,
                        )
                        db_collection_token = None
                    except Exception as exc:
                        _log_capture_failure(exc)

                response.headers[self.correlation_header] = correlation_id
                return response

        finally:
            if db_collection_token is not None:
                try:
                    finish_database_collection(db_collection_token)
                except Exception as exc:
                    _log_capture_failure(exc)
            try:
                self.threadline.telemetry.end_request_span_group(otel_group_token)
            except Exception as exc:
                _log_capture_failure(exc)
            if self.threadline.auto_tracer is not None and trace_token is not None:
                try:
                    self.threadline.auto_tracer.disable_for_current_flow(
                        trace_token
                    )
                except Exception as exc:
                    _log_capture_failure(exc)
            reset_correlation_id(correlation_token)
            reset_flow_id(flow_token)
            reset_parent_flow_id(parent_flow_token)
            reset_operation_id(operation_token)
            reset_parent_operation_id(parent_operation_token)
