import json

from .config import Settings
from .models import EventBatchRequest, ThreadlineEvent, SidecarAckResponse


class Emitter:
    def __init__(self, settings: Settings):
        self.settings = settings

    def emit(self, event: EventBatchRequest | ThreadlineEvent) -> SidecarAckResponse:
        if isinstance(event, ThreadlineEvent):
            batch = EventBatchRequest(events=[event])
        else:
            batch = event

            if not self.settings.enabled:
                return SidecarAckResponse(
                    accepted=True,
                    received_count=0,
                    message="Threadline emitter disabled",
                )

        print("[threadline] event batch")
        print(json.dumps(batch.model_dump(mode="json"), indent=2))

        return SidecarAckResponse(
            accepted=True,
            received_count=len(batch.events),
            message="Logged locally",
        )

    def close(self):
        pass
