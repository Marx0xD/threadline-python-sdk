from __future__ import annotations

from uuid import uuid4

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from ..client import Threadline
from ..context import (
    reset_correlation_id,
    reset_flow_id,
    set_correlation_id,
    set_flow_id,
)
from ..models import EventErrorInfo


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
            metadata={
                "method": method,
            },
        )

        try:
            response = await call_next(request)

            self.threadline.emit(
                event_kind="http.request.completed",
                status="completed",
                route=route,
                transport="http",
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