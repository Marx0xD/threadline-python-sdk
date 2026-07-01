from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel

from threadline.integrations.db.config import DatabaseTelemetryMode
class DatabaseOperation(Enum):
        SELECT = "SELECT"
        INSERT = "INSERT"
        UPDATE = "UPDATE"
        DELETE = "DELETE"
        OTHER = "OTHER"
class DatabaseInsightSeverity(Enum):
        INFO="INFO"
        WARNING = "WARNING"
        CRITICAL="CRITICAL"
        
class DatabaseInsightType(Enum):
        SLOW_QUERY = "SLOW_QUERY"
        REPEATED_QUERY = "REPEATED_QUERY"
        POSSIBLE_N_PLUS_ONE = "POSSIBLE_N_PLUS_ONE"
        DB_HEAVY_FLOW = "DB_HEAVY_FLOW"
        MANY_UNIQUE_QUERIES = "MANY_UNIQUE_QUERIES"

class DatabaseEventKind(Enum):
        SUMMARY_COMPLETED = "db.summary.completed"
        SCOPE_COMPLETED = "db.scope.completed"
        SCOPE_FAILED = "db.scope.failed"
        QUERY_STARTED = "db.query.started"
        QUERY_COMPLETED = "db.query.completed"
        QUERY_FAILED = "db.query.failed"
        QUERY_EVENTS_DROPPED = "db.query.events_dropped"

class DatabaseTelemetryModePolicy(BaseModel):
        emit_summary: bool = True
        emit_scopes: bool = False
        emit_query_events: bool = False

DATABASE_TELEMETRY_MODE_POLICIES: dict[DatabaseTelemetryMode, DatabaseTelemetryModePolicy] = {
        DatabaseTelemetryMode.SUMMARY: DatabaseTelemetryModePolicy(
                emit_summary=True,
                emit_scopes=False,
                emit_query_events=False,
        ),
        DatabaseTelemetryMode.SCOPED: DatabaseTelemetryModePolicy(
                emit_summary=True,
                emit_scopes=True,
                emit_query_events=False,
        ),
        DatabaseTelemetryMode.DEBUG: DatabaseTelemetryModePolicy(
                emit_summary=True,
                emit_scopes=True,
                emit_query_events=True,
        ),
}

def get_database_telemetry_mode_policy(mode: DatabaseTelemetryMode) -> DatabaseTelemetryModePolicy:
        return DATABASE_TELEMETRY_MODE_POLICIES[mode]

class DatabaseInsight(BaseModel):
        insight_type: DatabaseInsightType
        message: str
        severity: DatabaseInsightSeverity
        count: int | None = None
        query: str | None = None
        table: str | None = None
        fingerprintId: str | None = None
        operation: DatabaseOperation | None = None
        duration: float | None = None


class DatabaseFingerprintSummary(BaseModel):
    fingerprint_id: str
    statement_summary: Optional[str] = None
    operation: Optional[DatabaseOperation] = None
    table: Optional[str] = None
    count: int = 0
    total_duration_ms: float = 0.0
    max_duration_ms: float = 0.0
    avg_duration_ms: float = 0.0
    slow_count: int = 0
    failed_count: int = 0
    signal: Optional[str] = None
    severity: Optional[DatabaseInsightSeverity] = None
class DatabaseSummary(BaseModel):
    query_count: int = 0
    failed_query_count: int = 0
    total_duration_ms: float = 0.0
    slow_query_count: int = 0

    unique_fingerprint_count: int = 0
    repeated_fingerprint_count: int = 0

    operation_counts: Dict[str, int] = {}
    table_counts: Dict[str, int] = {}

    top_queries: List[DatabaseFingerprintSummary] = []
    insights: List[DatabaseInsight] = []

    capped: bool = False
    dropped_fingerprint_count: int = 0

class DatabaseQuery(BaseModel):
    fingerprint_id: Optional[str] = None
    statement_summary: Optional[str] = None
    statement_normalized: Optional[str] = None
    system: Optional[str] = None
    driver: Optional[str] = None
    operation: Optional[DatabaseOperation] = None
    table: Optional[str] = None
    duration_ms: Optional[float] = None
    rowcount: Optional[int] = None
    executemany: bool = False
    parameter_count: Optional[int] = None
class DatabaseScope(BaseModel):
    name: str
    query_count: int = 0
    failed_query_count: int = 0
    total_duration_ms: float = 0.0
    slow_query_count: int = 0
    top_queries: List[DatabaseFingerprintSummary] = []
    insights: List[DatabaseInsight] = []
    operation_counts: Dict[str, int] = {}
    table_counts: Dict[str, int] = {}

class DatabaseTelemetry(BaseModel):
    mode: DatabaseTelemetryMode
    system: Optional[str] = None
    driver: Optional[str] = None
    summary: Optional[DatabaseSummary] = None
    scope: Optional[DatabaseScope] = None
    query: Optional[DatabaseQuery] = None
    insights: List[DatabaseInsight] = []
class DatabaseObservation(BaseModel):
    system: Optional[str] = None
    driver: Optional[str] = None
    operation: DatabaseOperation = DatabaseOperation.OTHER
    table: Optional[str] = None
    fingerprint_id: Optional[str] = None
    statement_summary: Optional[str] = None
    statement_normalized: Optional[str] = None
    duration_ms: float = 0.0
    success: bool = True
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    rowcount: Optional[int] = None
    executemany: bool = False
    parameter_count: Optional[int] = None
