from contextvars import ContextVar, Token

from threadline.integrations.db.collector import DatabaseTelemetryCollector
from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.models import DatabaseObservation, DatabaseSummary

_current_db_collector: ContextVar[DatabaseTelemetryCollector | None] = ContextVar(
    "threadline_db_collector",
    default=None,
)


def get_current_db_collector() -> DatabaseTelemetryCollector | None:
    return _current_db_collector.get()


def start_database_collection(
    config: DatabaseTelemetryConfig | None = None,
) -> Token:
    collector = DatabaseTelemetryCollector(config)
    return _current_db_collector.set(collector)


def record_database_observation(observation: DatabaseObservation) -> None:
    collector = get_current_db_collector()
    if collector is None:
        return

    collector.record(observation)


def finish_database_collection(token: Token) -> DatabaseSummary | None:
    collector = get_current_db_collector()
    summary = collector.to_summary() if collector is not None else None
    _current_db_collector.reset(token)
    return summary
