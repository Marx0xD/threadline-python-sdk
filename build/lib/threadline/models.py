from typing import Any
from pydantic import BaseModel, Field
from datetime import datetime, timezone

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class EventErrorInfo(BaseModel):
    type: str = Field()
    message: str = Field()
    code: str | None = Field(default=None)
    stack: str | None = Field(default=None)

class ThreadlineEvent(BaseModel):
    event_id: str
    timestamp: datetime
    service_name: str
    environment: str
    route: str | None = None
    transport: str | None = None
    event_kind: str
    status: str
    correlation_id: str | None = None
    flow_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: EventErrorInfo | None = None

class EventBatchRequest(BaseModel):
    sdk_name: str = "threadline-python-sdk"
    sdk_version: str = "0.1.0"
    events: list[ThreadlineEvent] = Field(default_factory=list)


class SidecarAckResponse(BaseModel):
    accepted: bool
    received_count: int
    message: str | None = None
    failed_count: int = 0
    errors: list[str] = Field(default_factory=list)