import threading

import httpx

from threadline.config import Settings
from threadline.emitter import Emitter
from threadline.models import EventBatchRequest, ThreadlineEvent, utc_now


class FakeClient:
    def __init__(self, response: httpx.Response):
        self.response = response
        self.requests = []
        self.closed = False

    def post(self, url: str, json: dict):
        self.requests.append({"url": url, "json": json})
        return self.response

    def close(self):
        self.closed = True


def _settings(*, enabled: bool = True) -> Settings:
    return Settings(
        service_name="test-service",
        environment="test",
        sidecar_url="http://localhost:9999",
        enabled=enabled,
        project_key="project_test",
    )


def _event() -> ThreadlineEvent:
    return ThreadlineEvent(
        event_id="evt_test",
        timestamp=utc_now(),
        service_name="test-service",
        environment="test",
        event_kind="test.event",
        status="completed",
    )


def _response(status_code: int, text: str = "ok") -> httpx.Response:
    request = httpx.Request("POST", "http://localhost:9999/api/v1/ingest/")
    return httpx.Response(status_code, text=text, request=request)


def test_emit_posts_event_batch_to_backend():
    emitter = Emitter(_settings())
    emitter.client.close()
    fake_client = FakeClient(_response(202, '{"accepted": true}'))
    emitter.client = fake_client

    try:
        ack = emitter.emit(_event())
        assert emitter.flush(timeout_seconds=1.0)

        assert ack.accepted is True
        assert ack.received_count == 1
        assert fake_client.requests[0]["url"] == "http://localhost:9999/api/v1/ingest/"
        assert fake_client.requests[0]["json"]["project_key"] == "project_test"
        assert fake_client.requests[0]["json"]["events"][0]["event_id"] == "evt_test"
    finally:
        emitter.close()


def test_emit_returns_disabled_ack_without_posting():
    emitter = Emitter(_settings(enabled=False))
    emitter.client.close()
    fake_client = FakeClient(_response(202))
    emitter.client = fake_client

    try:
        ack = emitter.emit(_event())

        assert ack.accepted is True
        assert ack.received_count == 0
        assert fake_client.requests == []
    finally:
        emitter.close()


def test_emit_returns_failure_ack_for_backend_error():
    emitter = Emitter(_settings())
    emitter.client.close()
    fake_client = FakeClient(_response(500, "backend not ready"))
    emitter.client = fake_client

    try:
        ack = emitter.dispatch_telemetry(
            EventBatchRequest(project_key="project_test", events=[_event()])
        )

        assert ack.accepted is False
        assert ack.received_count == 0
        assert ack.failed_count == 1
        assert ack.errors == ["HTTP 500"]
    finally:
        emitter.close()


def test_close_flushes_pending_telemetry_in_order():
    emitter = Emitter(_settings())
    emitter.client.close()
    fake_client = FakeClient(_response(202))
    emitter.client = fake_client

    for index in range(3):
        event = _event().model_copy(
            update={"event_id": f"evt_{index}"},
        )
        assert emitter.emit(event).accepted is True

    emitter.close()

    assert [
        request["json"]["events"][0]["event_id"]
        for request in fake_client.requests
    ] == ["evt_0", "evt_1", "evt_2"]
    assert fake_client.closed is True


class BlockingClient:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.closed = False

    def post(self, url: str, json: dict):
        self.started.set()
        self.release.wait(timeout=2.0)
        return _response(202)

    def close(self):
        self.closed = True


def test_bounded_buffer_rejects_new_batch_when_full():
    settings = _settings().model_copy(update={"telemetry_queue_capacity": 1})
    emitter = Emitter(settings)
    emitter.client.close()
    blocking_client = BlockingClient()
    emitter.client = blocking_client

    try:
        assert emitter.emit(_event()).accepted is True
        assert blocking_client.started.wait(timeout=0.5)
        assert emitter.emit(_event()).accepted is True

        rejected = emitter.emit(_event())

        assert rejected.accepted is False
        assert rejected.failed_count == 1
        assert rejected.message == "Threadline telemetry buffer is full"
    finally:
        blocking_client.release.set()
        emitter.close()
