import json
from pathlib import Path
from uuid import UUID

import pytest

from threadline.source_version_provider import (
    SourceVersionProvider,
    find_source_state_path,
)


SOURCE_VERSION_KEY = "123e4567-e89b-12d3-a456-426614174000"
ROTATED_SOURCE_VERSION_KEY = "123e4567-e89b-12d3-a456-426614174001"


def _write_state(path: Path, state: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def _provider_for(path: Path) -> SourceVersionProvider:
    provider = SourceVersionProvider()
    provider.source_state_path = path
    return provider


def test_discovers_state_file_by_walking_upward(tmp_path, monkeypatch):
    state_path = tmp_path / ".threadline" / "source-state.json"
    nested_directory = tmp_path / "src" / "package"
    nested_directory.mkdir(parents=True)
    _write_state(state_path, {})
    monkeypatch.chdir(nested_directory)

    provider = SourceVersionProvider()

    assert provider.source_state_path == state_path


def test_discovery_returns_none_when_state_file_is_missing(tmp_path):
    assert find_source_state_path(tmp_path) is None


@pytest.mark.parametrize("status", ["pending", "confirmed"])
def test_reads_valid_current_key_regardless_of_status(tmp_path, status):
    state_path = tmp_path / "source-state.json"
    _write_state(
        state_path,
        {
            "schema_version": 1,
            "current": {
                "status": status,
                "source_version_key": SOURCE_VERSION_KEY,
            },
        },
    )

    assert _provider_for(state_path).get_current_key() == UUID(SOURCE_VERSION_KEY)


@pytest.mark.parametrize(
    "contents",
    [
        "not-json",
        "[]",
        '"value"',
    ],
)
def test_malformed_or_non_object_state_returns_none(tmp_path, contents):
    state_path = tmp_path / "source-state.json"
    state_path.write_text(contents, encoding="utf-8")

    assert _provider_for(state_path).get_current_key() is None


@pytest.mark.parametrize("schema_version", [2, "1", True, 1.0, None])
def test_unsupported_or_wrongly_typed_schema_version_returns_none(
    tmp_path,
    schema_version,
):
    state_path = tmp_path / "source-state.json"
    _write_state(
        state_path,
        {
            "schema_version": schema_version,
            "current": {"source_version_key": SOURCE_VERSION_KEY},
        },
    )

    assert _provider_for(state_path).get_current_key() is None


@pytest.mark.parametrize(
    "state",
    [
        {"schema_version": 1},
        {"schema_version": 1, "current": None},
        {"schema_version": 1, "current": []},
        {"schema_version": 1, "current": "current"},
    ],
)
def test_missing_null_or_wrongly_typed_current_returns_none(tmp_path, state):
    state_path = tmp_path / "source-state.json"
    _write_state(state_path, state)

    assert _provider_for(state_path).get_current_key() is None


@pytest.mark.parametrize(
    "key",
    [
        None,
        "",
        "not-a-uuid",
        12345678123456781234567812345678,
        [],
        {},
    ],
)
def test_missing_empty_malformed_or_wrongly_typed_key_returns_none(tmp_path, key):
    state_path = tmp_path / "source-state.json"
    current = {} if key is None else {"source_version_key": key}
    _write_state(
        state_path,
        {"schema_version": 1, "current": current},
    )

    assert _provider_for(state_path).get_current_key() is None


def test_unreadable_state_file_returns_none(tmp_path, monkeypatch):
    state_path = tmp_path / "source-state.json"
    provider = _provider_for(state_path)

    def deny_open(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "open", deny_open)

    assert provider.get_current_key() is None


def test_key_rotation_is_observed_without_recreating_provider(tmp_path):
    state_path = tmp_path / "source-state.json"
    _write_state(
        state_path,
        {
            "schema_version": 1,
            "current": {"source_version_key": SOURCE_VERSION_KEY},
        },
    )
    provider = _provider_for(state_path)

    assert provider.get_current_key() == UUID(SOURCE_VERSION_KEY)

    _write_state(
        state_path,
        {
            "schema_version": 1,
            "current": {"source_version_key": ROTATED_SOURCE_VERSION_KEY},
        },
    )

    assert provider.get_current_key() == UUID(ROTATED_SOURCE_VERSION_KEY)


def test_does_not_infer_key_from_other_state_fields(tmp_path):
    state_path = tmp_path / "source-state.json"
    _write_state(
        state_path,
        {
            "schema_version": 1,
            "current": None,
            "last_confirmed": {"source_version_key": SOURCE_VERSION_KEY},
            "pending_uploads": [{"source_version_key": SOURCE_VERSION_KEY}],
            "snapshot_hash": SOURCE_VERSION_KEY,
        },
    )

    assert _provider_for(state_path).get_current_key() is None
