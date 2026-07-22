from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from threadline.integrations.db.models import DatabaseTelemetry


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ClientAddress(BaseModel):
    host: str
    port: int


class EventErrorInfo(BaseModel):
    type: str = Field()
    message: str = Field()
    code: str | None = Field(default=None)
    stack: str | None = Field(default=None)


class HttpRequestEventFields(BaseModel):
    method: str | None = None
    url: str | None = None
    params: dict[str, Any] | None = None
    headers: dict[str, Any] | None = None
    cookies: dict[str, Any] | None = None
    body: Any | None = None
    expected_body_schema: dict[str, Any] | None = None
    client_address: ClientAddress | None = None


class OtelSpanEventFields(BaseModel):
    name: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    kind: str | None = None
    status_code: str | None = None
    status_description: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    start_time_unix_nano: int | None = None
    end_time_unix_nano: int | None = None
    duration_ms: float | None = None
    operation_id: str | None = None
    parent_operation_id: str | None = None


class OtelTraceEventFields(BaseModel):
    trace_id: str | None = None
    spans: list[OtelSpanEventFields] = Field(default_factory=list)
    request_span: OtelSpanEventFields | None = None


class ThreadlineEvent(BaseModel):
    event_id: str
    timestamp: datetime
    service_name: str
    environment: str
    otel: OtelTraceEventFields | None = None
    database: DatabaseTelemetry | None = None
    route: str | None = None
    transport: str | None = None
    event_kind: str
    status: str
    correlation_id: str | None = None
    flow_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: EventErrorInfo | None = None
    request: HttpRequestEventFields | None = None
    parent_flow_id: str | None = None
    operation_id: str | None = None
    parent_operation_id: str | None = None
    source_version_key: UUID | None = None


class EventBatchRequest(BaseModel):
    sdk_name: str = "threadline-python-sdk"
    sdk_version: str = "0.1.0"
    project_key: str = Field(..., min_length=1)
    events: list[ThreadlineEvent] = Field(default_factory=list)

    @field_validator("project_key")
    @classmethod
    def strip_and_validate_project_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value


class SidecarAckResponse(BaseModel):
    accepted: bool
    received_count: int
    message: str | None = None
    failed_count: int = 0
    errors: list[str] = Field(default_factory=list)
