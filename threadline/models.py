from typing import Any
from pydantic import BaseModel, Field
from datetime import datetime, timezone

# proccessable request- {'order_id': '552edd2c-8517-445e-b645-3fdc79ef448f', 'customer_id': 'cust_123', 'amount': 149.98, 'simulation': {'inventory_fail': False, 'payment_fail': False, 'missing_fulfillment': False, 'duplicate_fulfillment': False, 'swallow_fulfillment_exception': False, 'shipment_fail': False, 'slow_inventory_seconds': 0.0, 'slow_payment_seconds': 0.0, 'slow_shipment_seconds': 0.0}}
# url- http://downstream.local/internal/payments/authorize
# headers- {'host': 'downstream.local', 'accept': '*/*', 'accept-encoding': 'gzip, deflate', 'connection': 'keep-alive', 'user-agent': 'python-httpx/0.28.1', 'content-length': '353', 'content-type': 'application/json'}
# params- {}
# client_address- Address(host='127.0.0.1', port=123)
# cookies- {}
# method- POST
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

class ThreadlineEvent(BaseModel):
    event_id: str
    method: str | None = None
    url: str | None = None
    params: dict[str, Any] | None = None
    header: dict[str, Any] | None = None
    cookies: dict[str, Any] | None = None
    body: Any | None = None
    client_address: ClientAddress | None = None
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
