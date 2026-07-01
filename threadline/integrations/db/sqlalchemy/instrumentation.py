from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from threadline.integrations.db.base import (
    OptionalDatabaseDependencyError,
    missing_optional_dependency_message,
)
from threadline.integrations.db.config import DatabaseTelemetryConfig
from threadline.integrations.db.context import record_database_observation
from threadline.integrations.db.models import DatabaseObservation
from threadline.integrations.db.sql import build_sql_observation


SQLALCHEMY_EXTRA = "sqlalchemy"
_QUERY_START_ATTR = "_threadline_query_start_ns"


def _load_sqlalchemy_event() -> Any:
    try:
        from sqlalchemy import event
    except ImportError as exc:
        raise OptionalDatabaseDependencyError(
            missing_optional_dependency_message(SQLALCHEMY_EXTRA, "SQLAlchemy telemetry")
        ) from exc

    return event


class ThreadlineSqlAlchemyInstrumentation:
    name = "sqlalchemy"

    def __init__(
        self,
        engine: Any,
        *,
        config: DatabaseTelemetryConfig | None = None,
    ) -> None:
        self.engine = engine
        self.config = config or DatabaseTelemetryConfig()
        self._event = None
        self._is_installed = False
        self._listeners: list[tuple[str, Callable[..., Any]]] = []
        self.last_observation: DatabaseObservation | None = None

    def install(self) -> None:
        if self._is_installed:
            return

        self._event = _load_sqlalchemy_event()
        self._listeners = [
            ("before_cursor_execute", self._before_cursor_execute),
            ("after_cursor_execute", self._after_cursor_execute),
            ("handle_error", self._handle_error),
        ]

        for event_name, listener in self._listeners:
            self._event.listen(self.engine, event_name, listener)

        self._is_installed = True

    def uninstall(self) -> None:
        if not self._is_installed or self._event is None:
            return

        for event_name, listener in reversed(self._listeners):
            self._event.remove(self.engine, event_name, listener)

        self._listeners = []
        self._is_installed = False

    @property
    def is_installed(self) -> bool:
        return self._is_installed

    def _before_cursor_execute(
        self,
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        setattr(context, _QUERY_START_ATTR, time.perf_counter_ns())

    def _after_cursor_execute(
        self,
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        duration_ms = self._duration_ms_from_context(context)
        observation = build_sql_observation(
            statement=statement,
            duration_ms=duration_ms,
            config=self.config,
            system=self._dialect_name(conn),
            driver=self._dialect_driver(conn),
            parameters=parameters,
            rowcount=getattr(cursor, "rowcount", None),
            executemany=executemany,
            success=True,
        )
        self.last_observation = observation
        record_database_observation(observation)

    def _handle_error(self, exception_context: Any) -> None:
        statement = getattr(exception_context, "statement", None) or ""
        original_exception = getattr(exception_context, "original_exception", None)
        connection = getattr(exception_context, "connection", None)
        execution_context = getattr(exception_context, "execution_context", None)
        parameters = getattr(exception_context, "parameters", None)

        observation = build_sql_observation(
            statement=statement,
            duration_ms=self._duration_ms_from_context(execution_context),
            config=self.config,
            system=self._dialect_name(connection),
            driver=self._dialect_driver(connection),
            parameters=parameters,
            rowcount=None,
            executemany=self._executemany_from_context(execution_context),
            success=False,
            error_type=(
                type(original_exception).__name__
                if original_exception is not None
                else None
            ),
            error_message=(
                str(original_exception)
                if original_exception is not None
                else None
            ),
        )
        self.last_observation = observation
        record_database_observation(observation)

    def _duration_ms_from_context(self, context: Any) -> float:
        start_ns = getattr(context, _QUERY_START_ATTR, None)
        if start_ns is None:
            return 0.0

        return (time.perf_counter_ns() - start_ns) / 1_000_000

    def _dialect_name(self, conn: Any) -> str | None:
        engine = conn.engine if hasattr(conn, "engine") else conn
        dialect = getattr(engine, "dialect", None)
        return getattr(dialect, "name", None)

    def _dialect_driver(self, conn: Any) -> str | None:
        engine = conn.engine if hasattr(conn, "engine") else conn
        dialect = getattr(engine, "dialect", None)
        return getattr(dialect, "driver", None)

    def _executemany_from_context(self, context: Any) -> bool:
        return bool(getattr(context, "executemany", False))


def instrument_sqlalchemy(
    engine: Any,
    *,
    config: DatabaseTelemetryConfig | None = None,
) -> ThreadlineSqlAlchemyInstrumentation:
    instrumentation = ThreadlineSqlAlchemyInstrumentation(engine, config=config)
    instrumentation.install()
    return instrumentation
