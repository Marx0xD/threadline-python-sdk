import json
from pathlib import Path
from uuid import UUID

SOURCE_STATE_RELATIVE_PATH = Path(".threadline") / "source-state.json"


def find_source_state_path(
    start: Path | None = None,
) -> Path | None:
    try:
        current = (start if start is not None else Path.cwd()).resolve()

        for directory in (current, *current.parents):
            candidate = directory / SOURCE_STATE_RELATIVE_PATH

            if candidate.is_file():
                return candidate

    except OSError:
        return None
    return None


class SourceVersionProvider:
    def __init__(self) -> None:
        self.source_state_path = find_source_state_path()

    def get_current_key(self) -> UUID | None:
        if self.source_state_path is None:
            return None

        try:
            with self.source_state_path.open(
                "r",
                encoding="utf-8",
            ) as source_state:
                data = json.load(source_state)

            if not isinstance(data, dict):
                return None

            schema_version = data.get("schema_version")
            if type(schema_version) is not int or schema_version != 1:
                return None

            current = data.get("current")
            if not isinstance(current, dict):
                return None

            current_key = current.get("source_version_key")
            if not isinstance(current_key, str) or not current_key:
                return None

            return UUID(str(current_key))

        except (
            OSError,
            json.JSONDecodeError,
            RecursionError,
            TypeError,
            ValueError,
        ):
            return None
