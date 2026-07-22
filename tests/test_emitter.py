import httpx

from threadline.config import Settings
from threadline.emitter import Emitter
from threadline.models import ThreadlineEvent, utc_now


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

    ack = emitter.emit(_event())

    assert ack.accepted is True
    assert ack.received_count == 1
    assert fake_client.requests[0]["url"] == "http://localhost:9999/api/v1/ingest/"
    assert fake_client.requests[0]["json"]["project_key"] == "project_test"
    assert fake_client.requests[0]["json"]["events"][0]["event_id"] == "evt_test"


def test_emit_returns_disabled_ack_without_posting():
    emitter = Emitter(_settings(enabled=False))
    emitter.client.close()
    fake_client = FakeClient(_response(202))
    emitter.client = fake_client

    ack = emitter.emit(_event())

    assert ack.accepted is True
    assert ack.received_count == 0
    assert fake_client.requests == []


def test_emit_returns_failure_ack_for_backend_error():
    emitter = Emitter(_settings())
    emitter.client.close()
    fake_client = FakeClient(_response(500, "backend not ready"))
    emitter.client = fake_client

    ack = emitter.emit(_event())

    assert ack.accepted is False
    assert ack.received_count == 0
    assert ack.failed_count == 1
    assert ack.errors == ["backend not ready"]
