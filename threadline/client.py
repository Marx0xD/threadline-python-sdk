from typing import Any
from uuid import uuid4

from .config import Settings
from .context import get_correlation_id, get_flow_id
from .emitter import Emitter
from .models import ClientAddress, EventErrorInfo, ThreadlineEvent, SidecarAckResponse, utc_now


class Threadline:
    def __init__(
        self,
        service_name: str,
        environment: str,
        sidecar_url: str,
        timeout_seconds: float = 2.0,
        enabled: bool = True,
    ):
        self.settings = Settings(
            service_name=service_name,
            environment=environment,
            sidecar_url=sidecar_url,
            timeout_seconds=timeout_seconds,
            enabled=enabled,
        )
        self.emitter = Emitter(self.settings)

    def emit(
        self,
        event_kind: str,
        status: str,
        *,
        route: str | None = None,
        transport: str | None = None,
        correlation_id: str | None = None,
        flow_id: str | None = None,
        method: str | None = None,
        url: str | None = None,
        params: dict[str, Any] | None = None,
        header: dict[str, Any] | None = None,
        cookies: dict[str, Any] | None = None,
        body: Any | None = None,
        client_address: ClientAddress | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
    ) -> SidecarAckResponse:
        event = ThreadlineEvent(
            event_id=f"evt_{uuid4().hex}",
            method=method,
            url=url,
            params=params,
            header=header,
            cookies=cookies,
            body=body,
            client_address=client_address,
            timestamp=utc_now(),
            service_name=self.settings.service_name,
            environment=self.settings.environment,
            route=route,
            transport=transport,
            event_kind=event_kind,
            status=status,
            correlation_id=correlation_id or get_correlation_id(),
            flow_id=flow_id or get_flow_id(),
            metadata=metadata or {},
            error=error,
        )
        return self.emitter.emit(event)

    def step(
        self,
        name: str,
        *,
        route: str | None = None,
        transport: str | None = None,
        correlation_id: str | None = None,
        flow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
        status: str = "completed",
    ) -> SidecarAckResponse:
        return self.emit(
            event_kind=name,
            status=status,
            route=route,
            transport=transport,
            correlation_id=correlation_id,
            flow_id=flow_id,
            metadata=metadata,
            error=error,
        )

    def transition(
        self,
        entity_type: str,
        entity_id: str,
        from_state: str,
        to_state: str,
        *,
        route: str | None = None,
        transport: str | None = None,
        correlation_id: str | None = None,
        flow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
        status: str = "completed",
    ) -> SidecarAckResponse:
        payload = dict(metadata or {})
        payload.update(
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "from_state": from_state,
                "to_state": to_state,
            }
        )

        return self.emit(
            event_kind=f"{entity_type}.transition",
            status=status,
            route=route,
            transport=transport,
            correlation_id=correlation_id,
            flow_id=flow_id,
            metadata=payload,
            error=error,
        )

    def close(self) -> None:
        self.emitter.close()
