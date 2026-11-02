import json
import threading
import time
import traceback
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from threadline.client import Threadline
from threadline.config import RequestCaptureConfig
from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.context import record_database_observation
from threadline.integrations.db.models import (
    DatabaseObservation,
    DatabaseOperation,
)
from threadline.integrations.fastapi import ThreadlineMiddleware
from threadline.sanitization import REDACTED


class RecordingClient:
    def __init__(self):
        self.requests: list[dict] = []
        self.closed = False
        self._lock = threading.Lock()

    def post(self, url: str, json: dict):
        with self._lock:
            self.requests.append({"url": url, "json": json})
        request = httpx.Request("POST", url)
        return httpx.Response(202, json={"accepted": True}, request=request)

    def close(self):
        self.closed = True

    def events(self) -> list[dict]:
        with self._lock:
            return [
                event
                for request in self.requests
                for event in request["json"]["events"]
            ]


class SlowUnavailableClient:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.closed = False

    def post(self, url: str, json: dict):
        self.started.set()
        self.release.wait(timeout=2.0)
        raise httpx.ConnectError("backend-token=must-not-be-logged")

    def close(self):
        self.closed = True


def _threadline(
    *,
    request_capture_config: RequestCaptureConfig | None = None,
) -> Threadline:
    return Threadline(
        service_name="test-service",
        environment="test",
        sidecar_url="http://localhost:9999",
        project_key="project_test",
        otel_enabled=False,
        request_capture_config=request_capture_config,
    )


def _replace_client(threadline: Threadline, client) -> None:
    threadline.emitter.client.close()
    threadline.emitter.client = client


def _decimal_failure(local_only_secret: str):
    total = Decimal("12.50")
    return total * 0.10


def test_unhandled_exception_keeps_original_traceback_and_serializes_stack():
    threadline = _threadline()
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    @app.get("/orders")
    async def orders():
        local_secret = "local-value-must-not-appear"
        return {"discount": _decimal_failure(local_secret)}

    try:
        with TestClient(app) as client:
            with pytest.raises(TypeError) as raised:
                client.get("/orders")

        assert any(
            frame.name == "_decimal_failure"
            for frame in traceback.extract_tb(raised.value.__traceback__)
        )
        assert threadline.flush(timeout_seconds=1.0)

        events = recording_client.events()
        assert [event["event_kind"] for event in events] == [
            "http.request.started",
            "http.request.failed",
        ]
        failure = events[-1]
        stack = failure["error"]["stack"]

        assert failure["error"]["type"] == "TypeError"
        assert "unsupported operand type" in failure["error"]["message"]
        assert stack is not None
        assert "test_fastapi_reliability.py" in stack
        assert "_decimal_failure" in stack
        assert (
            f"line {_decimal_failure.__code__.co_firstlineno + 2}, "
            "in _decimal_failure"
        ) in stack
        assert "return total * 0.10" in stack
        assert "TypeError: unsupported operand type" in stack
        assert "local-value-must-not-appear" not in stack
    finally:
        threadline.close()


def test_sensitive_request_data_is_sanitized_recursively():
    capture_config = RequestCaptureConfig(
        capture_body=True,
        capture_cookies=True,
        additional_sensitive_fields={"private_code"},
        additional_sensitive_headers={"x-private-header"},
    )
    threadline = _threadline(request_capture_config=capture_config)
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    @app.post("/orders")
    async def orders(request: Request):
        return await request.json()

    body = {
        "name": "visible",
        "password": "body-password",
        "nested": {
            "client_secret": "nested-secret",
            "items": [
                {"accessToken": "list-token", "safe": "kept"},
                {"private_code": "private-value"},
            ],
        },
    }

    try:
        with TestClient(app) as client:
            response = client.post(
                "/orders?access_token=query-secret&safe=visible-query",
                headers={
                    "Authorization": "Bearer header-secret",
                    "X-API-Key": "api-key-secret",
                    "X-Private-Header": "custom-header-secret",
                    "X-Visible": "visible-header",
                    "Cookie": "session_id=cookie-secret; theme=dark",
                    "X-Correlation-ID": "corr_test",
                    "X-Parent-Flow-ID": "flow_parent",
                    "X-Parent-Operation-ID": "op_parent",
                },
                json=body,
            )

        assert response.status_code == 200
        assert response.json() == body
        assert response.headers["X-Correlation-ID"] == "corr_test"
        assert threadline.flush(timeout_seconds=1.0)

        events = recording_client.events()
        assert [event["event_kind"] for event in events] == [
            "http.request.started",
            "http.request.completed",
        ]
        request_data = events[0]["request"]
        header_names = {name.lower() for name in request_data["headers"]}

        assert "authorization" not in header_names
        assert "x-api-key" not in header_names
        assert "x-private-header" not in header_names
        assert "cookie" not in header_names
        assert request_data["headers"]["x-visible"] == "visible-header"
        assert request_data["cookies"] == {
            "session_id": REDACTED,
            "theme": REDACTED,
        }
        assert request_data["params"] == {
            "access_token": REDACTED,
            "safe": "visible-query",
        }
        assert "query-secret" not in request_data["url"]
        assert request_data["body"] == {
            "name": "visible",
            "password": REDACTED,
            "nested": {
                "client_secret": REDACTED,
                "items": [
                    {"accessToken": REDACTED, "safe": "kept"},
                    {"private_code": REDACTED},
                ],
            },
        }

        serialized_events = json.dumps(events)
        for secret in (
            "body-password",
            "nested-secret",
            "list-token",
            "private-value",
            "query-secret",
            "header-secret",
            "api-key-secret",
            "custom-header-secret",
            "cookie-secret",
        ):
            assert secret not in serialized_events

        for event in events:
            assert event["correlation_id"] == "corr_test"
            assert event["parent_flow_id"] == "flow_parent"
            assert event["parent_operation_id"] == "op_parent"
            assert event["flow_id"] == events[0]["flow_id"]
            assert event["operation_id"] == events[0]["operation_id"]
    finally:
        threadline.close()


def test_request_body_and_cookies_are_excluded_by_default():
    threadline = _threadline()
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    @app.post("/echo")
    async def echo():
        return JSONResponse({"ok": True})

    try:
        with TestClient(app) as client:
            response = client.post(
                "/echo",
                headers={"Cookie": "session=cookie-secret"},
                json={"visible": "body-is-not-captured"},
            )

        assert response.status_code == 200
        assert threadline.flush(timeout_seconds=1.0)
        request_data = recording_client.events()[0]["request"]
        assert request_data["body"] is None
        assert request_data["cookies"] is None
        assert "cookie" not in {
            name.lower() for name in request_data["headers"]
        }
    finally:
        threadline.close()


def test_slow_unavailable_backend_does_not_delay_application(caplog):
    threadline = _threadline()
    slow_client = SlowUnavailableClient()
    _replace_client(threadline, slow_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    @app.get("/health")
    async def health():
        return {"ok": True}

    try:
        with TestClient(app) as client:
            started_at = time.monotonic()
            response = client.get("/health")
            elapsed = time.monotonic() - started_at

        assert response.status_code == 200
        assert response.json() == {"ok": True}
        assert elapsed < 0.5
        assert slow_client.started.wait(timeout=0.5)

        slow_client.release.set()
        assert threadline.flush(timeout_seconds=1.0)
        assert "backend-token=must-not-be-logged" not in caplog.text
    finally:
        slow_client.release.set()
        threadline.close()


def test_database_summary_event_remains_ordered_after_request_events():
    threadline = _threadline()
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(
        ThreadlineMiddleware,
        threadline=threadline,
        database_telemetry_config=DatabaseTelemetryConfig(),
    )

    @app.get("/users")
    async def users():
        record_database_observation(
            DatabaseObservation(
                operation=DatabaseOperation.SELECT,
                table="users",
                fingerprint_id="select-users",
                statement_summary="SELECT * FROM users WHERE id = ?",
                duration_ms=12.5,
            )
        )
        return {"ok": True}

    try:
        with TestClient(app) as client:
            response = client.get("/users")

        assert response.status_code == 200
        assert threadline.flush(timeout_seconds=1.0)
        events = recording_client.events()
        assert [event["event_kind"] for event in events] == [
            "http.request.started",
            "http.request.completed",
            "db.summary.completed",
        ]
        assert events[-1]["database"]["summary"]["query_count"] == 1
        assert events[-1]["operation_id"] == events[0]["operation_id"]
        assert events[-1]["correlation_id"] == events[0]["correlation_id"]
    finally:
        threadline.close()


def test_http_5xx_response_retains_existing_completed_classification():
    threadline = _threadline()
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    @app.get("/unavailable")
    async def unavailable():
        return JSONResponse({"ok": False}, status_code=503)

    try:
        with TestClient(app) as client:
            response = client.get("/unavailable")

        assert response.status_code == 503
        assert threadline.flush(timeout_seconds=1.0)
        events = recording_client.events()
        assert [event["event_kind"] for event in events] == [
            "http.request.started",
            "http.request.completed",
        ]
        assert events[-1]["status"] == "completed"
        assert events[-1]["metadata"]["status_code"] == 503
    finally:
        threadline.close()


def test_open_telemetry_function_spans_remain_attached_to_completed_event():
    threadline = Threadline(
        service_name="test-service",
        environment="test",
        sidecar_url="http://localhost:9999",
        project_key="project_test",
        otel_enabled=True,
        auto_trace_enabled=True,
        auto_trace_include_paths=[__file__],
    )
    recording_client = RecordingClient()
    _replace_client(threadline, recording_client)

    app = FastAPI()
    app.add_middleware(ThreadlineMiddleware, threadline=threadline)

    def calculate_total():
        return 42

    @app.get("/total")
    async def total():
        return {"total": calculate_total()}

    try:
        with TestClient(app) as client:
            response = client.get("/total")

        assert response.status_code == 200
        assert threadline.flush(timeout_seconds=1.0)
        completed = recording_client.events()[-1]
        span_names = [span["name"] for span in completed["otel"]["spans"]]
        assert any(name.endswith(".calculate_total") for name in span_names)
        assert all(
            span["operation_id"] is not None
            for span in completed["otel"]["spans"]
        )
    finally:
        threadline.close()
