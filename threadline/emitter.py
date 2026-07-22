import json
import httpx

from .config import Settings
from .models import EventBatchRequest, ThreadlineEvent, SidecarAckResponse


class Emitter:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.Client(timeout=self.settings.timeout_seconds)

    def dispatch_telemetry(self, batch: EventBatchRequest) -> SidecarAckResponse:
        print(
            f"[threadline] dispatching telemetry event batch - {batch.model_dump_json(indent=2)}"
        )

        try:
            response = self.client.post(
                self._ingest_url(),
                json=batch.model_dump(mode="json"),
            )
            self._log_backend_response(response)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=len(batch.events),
                message=f"Threadline backend returned HTTP {exc.response.status_code}",
                errors=[exc.response.text],
            )
        except httpx.HTTPError as exc:
            print(f"[threadline] Error dispatching telemetry event batch: {exc}")
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=len(batch.events),
                message="Failed to dispatch telemetry event batch",
                errors=[str(exc)],
            )

        return SidecarAckResponse(
            accepted=True,
            received_count=len(batch.events),
            message="Dispatched to Threadline backend",
        )

    def emit(self, event: EventBatchRequest | ThreadlineEvent) -> SidecarAckResponse:
        if not self.settings.enabled:
            return SidecarAckResponse(
                accepted=True,
                received_count=0,
                message="Threadline emitter disabled",
            )

        if isinstance(event, ThreadlineEvent):
            batch = EventBatchRequest(
                project_key=self.settings.project_key,
                events=[event],
            )
        else:
            batch = event.model_copy(update={"project_key": self.settings.project_key})

        return self.dispatch_telemetry(batch)

    def close(self) -> None:
        self.client.close()

    def _ingest_url(self) -> str:
        return f"{str(self.settings.sidecar_url).rstrip('/')}/api/v1/ingest/"

    def _log_backend_response(self, response: httpx.Response) -> None:
        print(f"[threadline] backend response HTTP {response.status_code}")
        if not response.content:
            return

        try:
            response_body = json.dumps(response.json(), indent=2)
        except ValueError:
            response_body = response.text

        print(response_body)
