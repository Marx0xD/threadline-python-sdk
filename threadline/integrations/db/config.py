from enum import Enum

from pydantic import BaseModel


class DatabaseTelemetryMode(str, Enum):
    SUMMARY = "summary"
    SCOPED = "scoped"
    DEBUG = "debug"


class DatabaseTelemetryConfig(BaseModel):
    enabled: bool = True
    mode: DatabaseTelemetryMode = DatabaseTelemetryMode.SUMMARY

    slow_query_ms: float = 100.0
    n_plus_one_threshold: int = 10

    max_fingerprints_per_flow: int = 50
    max_tables_per_flow: int = 25
    max_insights_per_flow: int = 10
    max_query_events_per_flow: int = 100

    capture_normalized_sql: bool = False
    statement_max_length: int = 500
    capture_statement_summary: bool = True
    capture_table_names: bool = True
