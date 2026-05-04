from __future__ import annotations

from uuid import uuid4
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from threadline.integrations.utils.get_expected_body_schema import get_expected_body_schema

from ..client import Threadline
from ..context import (
    reset_correlation_id,
    reset_flow_id,
    set_correlation_id,
    set_flow_id,
)
from ..models import ClientAddress, EventErrorInfo, HttpRequestEventFields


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
        route = request.url.path
        method = request.method
        self.threadline.emit(
            event_kind="http.request.started",
            status="started",
            route=route,
            transport="http",
            request=request_fields,
            metadata={
                "method": method,
            },
        )

        try:
            response = await call_next(request)
            expected_body_schema = get_expected_body_schema(request)
            print("Expected body schema:", expected_body_schema)
            request_fields.expected_body_schema = expected_body_schema

            self.threadline.emit(
                event_kind="http.request.completed",
                status="completed",
                route=route,
                transport="http",
                request=request_fields,
                metadata={
                    "method": method,
                    "status_code": response.status_code,
                },
            )

            response.headers[self.correlation_header] = correlation_id
            return response

        except Exception as exc:
            self.threadline.emit(
                event_kind="http.request.failed",
                status="failed",
                route=route,
                transport="http",
                request=request_fields,
                metadata={
                    "method": method,
                },
                error=EventErrorInfo(
                    type=type(exc).__name__,
                    message=str(exc),
                ),
            )
            raise

        finally:
            reset_correlation_id(correlation_token)
            reset_flow_id(flow_token)
