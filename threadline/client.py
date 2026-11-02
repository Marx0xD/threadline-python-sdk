from typing import Any
from uuid import UUID, uuid4

from threadline.instrumentations.base import InstrumentationBase
from threadline.instrumentations.utils.install_instrumentation import (
    install_instrumentations,
)
from threadline.integrations.db.models import DatabaseTelemetry
from threadline.source_version_provider import SourceVersionProvider
from threadline.telemetry.otel import ThreadlineTelemetry
from threadline.tracing.auto_user_code import UserCodeAutoTracer

from .config import RequestCaptureConfig, Settings
from .context import (
    get_correlation_id,
    get_flow_id,
    get_operation_id,
    get_parent_flow_id,
    get_parent_operation_id,
)
from .emitter import Emitter
from .models import (
    EventErrorInfo,
    HttpRequestEventFields,
    OtelTraceEventFields,
    SidecarAckResponse,
    ThreadlineEvent,
    utc_now,
)

_UNSET = object()


class Threadline:
    def __init__(
        self,
        service_name: str,
        environment: str,
        sidecar_url: str,
        project_key: str,
        timeout_seconds: float = 2.0,
        enabled: bool = True,
        auto_trace_project_root: str | None = None,
        auto_trace_include_paths: list[str] | None = None,
        auto_trace_exclude_paths: list[str] | None = None,
        auto_trace_max_depth: int = 25,
        otel_enabled: bool = True,
        otel_setup_provider: bool = False,
        otel_console_exporter_enabled: bool = False,
        otel_output_file: str | None = None,
        auto_trace_enabled: bool = False,
        instrumentations: list[str] | None = None,
        request_capture_config: RequestCaptureConfig | None = None,
        telemetry_queue_capacity: int = 1_000,
        telemetry_shutdown_timeout_seconds: float = 5.0,
    ):
        self.settings = Settings(
            service_name=service_name,
            environment=environment,
            sidecar_url=sidecar_url,
            timeout_seconds=timeout_seconds,
            enabled=enabled,
            project_key=project_key,
            request_capture=(
                request_capture_config
                if request_capture_config is not None
                else RequestCaptureConfig()
            ),
            telemetry_queue_capacity=telemetry_queue_capacity,
            telemetry_shutdown_timeout_seconds=(
                telemetry_shutdown_timeout_seconds
            ),
        )
        self.source_version_provider = SourceVersionProvider()
        self.emitter = Emitter(self.settings)
        self.telemetry = ThreadlineTelemetry(
            service_name=service_name,
            environment=environment,
            enabled=otel_enabled,
            setup_provider=otel_setup_provider,
            console_exporter_enabled=otel_console_exporter_enabled,
            otel_output_file=otel_output_file,
        )
        self.telemetry.setup()
        self.auto_tracer = None
        if auto_trace_enabled:
            self.auto_tracer = UserCodeAutoTracer(
                telemetry=self.telemetry,
                project_root=auto_trace_project_root,
                include_paths=auto_trace_include_paths,
                exclude_paths=auto_trace_exclude_paths,
                max_depth=auto_trace_max_depth,
            )
            self.auto_tracer.install()
        self.instrumentations = instrumentations or []
        self.installed_instrumentations: dict[str, InstrumentationBase] = (
            install_instrumentations(self.instrumentations)
        )

    def _get_source_version_key(self) -> UUID | None:
        try:
            return self.source_version_provider.get_current_key()
        except Exception:
            return None

    def emit(
        self,
        event_kind: str,
        status: str,
        *,
        route: str | None = None,
        transport: str | None = None,
        correlation_id: str | None = None,
        flow_id: str | None = None,
        parent_flow_id: str | None = None,
        request: HttpRequestEventFields | None = None,
        otel: OtelTraceEventFields | None = None,
        database: DatabaseTelemetry | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
        operation_id: str | None = None,
        parent_operation_id: str | None | object = _UNSET,
    ) -> SidecarAckResponse:
        resolved_operation_id = operation_id or f"op_{uuid4().hex}"
        resolved_parent_operation_id = (
            get_operation_id() or get_parent_operation_id()
            if parent_operation_id is _UNSET
            else parent_operation_id
        )
        current_key = self._get_source_version_key()
        event = ThreadlineEvent(
            event_id=f"evt_{uuid4().hex}",
            timestamp=utc_now(),
            service_name=self.settings.service_name,
            environment=self.settings.environment,
            route=route,
            transport=transport,
            event_kind=event_kind,
            status=status,
            correlation_id=correlation_id or get_correlation_id(),
            flow_id=flow_id or get_flow_id(),
            otel=otel,
            database=database,
            metadata=metadata or {},
            error=error,
            request=request,
            parent_flow_id=parent_flow_id or get_parent_flow_id(),
            operation_id=resolved_operation_id,
            parent_operation_id=resolved_parent_operation_id,
            source_version_key=current_key,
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
        parent_flow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
        status: str = "completed",
        operation_id: str | None = None,
        parent_operation_id: str | None | object = _UNSET,
    ) -> SidecarAckResponse:
        return self.emit(
            event_kind=name,
            status=status,
            route=route,
            transport=transport,
            correlation_id=correlation_id,
            flow_id=flow_id,
            parent_flow_id=parent_flow_id,
            operation_id=operation_id,
            parent_operation_id=parent_operation_id,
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
        parent_flow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        error: EventErrorInfo | None = None,
        status: str = "completed",
        operation_id: str | None = None,
        parent_operation_id: str | None | object = _UNSET,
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
            parent_flow_id=parent_flow_id,
            operation_id=operation_id,
            parent_operation_id=parent_operation_id,
            metadata=payload,
            error=error,
        )

    def close(self) -> None:
        try:
            if self.auto_tracer is not None:
                self.auto_tracer.uninstall()

            if self.installed_instrumentations:
                for instrumentation in reversed(
                    self.installed_instrumentations.values()
                ):
                    instrumentation.uninstall()
        finally:
            try:
                self.emitter.close()
            finally:
                self.telemetry.shutdown()

    def flush(self, timeout_seconds: float | None = None) -> bool:
        return self.emitter.flush(timeout_seconds=timeout_seconds)
