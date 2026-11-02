import json
from pathlib import Path

import httpx

from threadline.client import Threadline


SOURCE_VERSION_KEY = "123e4567-e89b-12d3-a456-426614174000"


class FakeClient:
    def __init__(self):
        self.requests = []

    def post(self, url: str, json: dict):
        self.requests.append({"url": url, "json": json})
        request = httpx.Request("POST", url)
        return httpx.Response(202, json={"accepted": True}, request=request)

    def close(self):
        pass


def _threadline(tmp_path: Path, monkeypatch, state: object | None) -> Threadline:
    if state is not None:
        state_path = tmp_path / ".threadline" / "source-state.json"
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps(state), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    threadline = Threadline(
        service_name="test-service",
        environment="test",
        sidecar_url="http://localhost:9999",
        project_key="project_test",
        otel_enabled=False,
    )
    threadline.emitter.client.close()
    threadline.emitter.client = FakeClient()
    return threadline


def test_emits_and_serializes_current_source_version_key(tmp_path, monkeypatch):
    threadline = _threadline(
        tmp_path,
        monkeypatch,
        {
            "schema_version": 1,
            "current": {"source_version_key": SOURCE_VERSION_KEY},
        },
    )

    try:
        acknowledgement = threadline.step("test.step")
        assert threadline.flush(timeout_seconds=1.0)
        payload = threadline.emitter.client.requests[0]["json"]

        assert acknowledgement.accepted is True
        assert payload["events"][0]["source_version_key"] == SOURCE_VERSION_KEY
    finally:
        threadline.close()


def test_emits_with_null_source_version_key_when_state_is_unavailable(
    tmp_path,
    monkeypatch,
):
    threadline = _threadline(tmp_path, monkeypatch, None)

    try:
        acknowledgement = threadline.transition("order", "123", "new", "paid")
        assert threadline.flush(timeout_seconds=1.0)
        payload = threadline.emitter.client.requests[0]["json"]

        assert acknowledgement.accepted is True
        assert payload["events"][0]["source_version_key"] is None
    finally:
        threadline.close()
