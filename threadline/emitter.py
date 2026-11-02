from __future__ import annotations

import logging
from queue import Empty, Full, Queue
from threading import Condition, Thread, current_thread
from time import monotonic

import httpx

from .config import Settings
from .models import EventBatchRequest, SidecarAckResponse, ThreadlineEvent


logger = logging.getLogger(__name__)
_STOP = object()


class Emitter:
    """Queues telemetry for ordered delivery on a background thread."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.Client(timeout=self.settings.timeout_seconds)
        self._queue: Queue[EventBatchRequest | object] = Queue(
            maxsize=self.settings.telemetry_queue_capacity
        )
        self._state = Condition()
        self._pending_count = 0
        self._accepting = bool(self.settings.enabled)
        self._closed = False
        self._worker: Thread | None = None

        if self.settings.enabled:
            self._worker = Thread(
                target=self._run,
                name="threadline-telemetry",
                daemon=True,
            )
            self._worker.start()

    def dispatch_telemetry(self, batch: EventBatchRequest) -> SidecarAckResponse:
        """Deliver one batch synchronously.

        Application-facing calls use :meth:`emit`, which invokes this method only
        from the background worker. Keeping this method synchronous also retains
        compatibility for callers and tests that explicitly dispatch a batch.
        """

        try:
            response = self.client.post(
                self._ingest_url(),
                json=batch.model_dump(mode="json"),
            )
            self._log_backend_response(response)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            logger.warning(
                "Threadline telemetry delivery failed with HTTP %s",
                status_code,
            )
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=len(batch.events),
                message=f"Threadline backend returned HTTP {status_code}",
                errors=[f"HTTP {status_code}"],
            )
        except httpx.HTTPError as exc:
            error_type = type(exc).__name__
            logger.warning(
                "Threadline telemetry delivery failed (%s)",
                error_type,
            )
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=len(batch.events),
                message="Failed to dispatch telemetry event batch",
                errors=[error_type],
            )
        except Exception as exc:
            # A custom HTTP transport or serializer must never terminate the
            # delivery worker or escape into instrumented application code.
            error_type = type(exc).__name__
            logger.warning(
                "Threadline telemetry delivery failed (%s)",
                error_type,
            )
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=len(batch.events),
                message="Failed to dispatch telemetry event batch",
                errors=[error_type],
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

        try:
            if isinstance(event, ThreadlineEvent):
                batch = EventBatchRequest(
                    project_key=self.settings.project_key,
                    events=[event.model_copy(deep=True)],
                )
            else:
                batch = event.model_copy(
                    update={"project_key": self.settings.project_key},
                    deep=True,
                )
        except Exception as exc:
            error_type = type(exc).__name__
            logger.warning(
                "Threadline telemetry could not be queued (%s)",
                error_type,
            )
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=1,
                message="Failed to queue telemetry",
                errors=[error_type],
            )

        event_count = len(batch.events)
        with self._state:
            if not self._accepting:
                return SidecarAckResponse(
                    accepted=False,
                    received_count=0,
                    failed_count=event_count,
                    message="Threadline emitter is closed",
                )
            self._pending_count += 1

        try:
            self._queue.put_nowait(batch)
        except Full:
            with self._state:
                self._pending_count -= 1
                self._state.notify_all()
            logger.warning("Threadline telemetry buffer is full; dropping batch")
            return SidecarAckResponse(
                accepted=False,
                received_count=0,
                failed_count=event_count,
                message="Threadline telemetry buffer is full",
            )

        return SidecarAckResponse(
            accepted=True,
            received_count=event_count,
            message="Queued for delivery to Threadline backend",
        )

    def flush(self, timeout_seconds: float | None = None) -> bool:
        timeout = (
            self.settings.telemetry_shutdown_timeout_seconds
            if timeout_seconds is None
            else max(timeout_seconds, 0.0)
        )
        deadline = monotonic() + timeout

        with self._state:
            while self._pending_count:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return False
                self._state.wait(timeout=remaining)
            return True

    def close(self) -> None:
        with self._state:
            if self._closed:
                return
            self._closed = True
            self._accepting = False

        worker = self._worker
        if worker is None:
            self._close_client()
            return

        flushed = self.flush()
        if not flushed:
            dropped = self._discard_queued_batches()
            logger.warning(
                "Threadline telemetry shutdown timed out; dropped %s queued batches",
                dropped,
            )

        self._queue.put(_STOP)
        if worker is not current_thread():
            worker.join(timeout=self.settings.timeout_seconds + 0.5)

        if worker.is_alive():
            logger.warning("Threadline telemetry worker did not stop before timeout")

    def _run(self) -> None:
        try:
            while True:
                item = self._queue.get()
                try:
                    if item is _STOP:
                        return
                    if isinstance(item, EventBatchRequest):
                        self.dispatch_telemetry(item)
                finally:
                    self._queue.task_done()
                    if item is not _STOP:
                        with self._state:
                            self._pending_count -= 1
                            self._state.notify_all()
        finally:
            self._close_client()

    def _discard_queued_batches(self) -> int:
        dropped = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except Empty:
                break

            self._queue.task_done()
            if item is _STOP:
                continue
            dropped += 1

        if dropped:
            with self._state:
                self._pending_count -= dropped
                self._state.notify_all()
        return dropped

    def _ingest_url(self) -> str:
        return f"{str(self.settings.sidecar_url).rstrip('/')}/api/v1/ingest/"

    def _close_client(self) -> None:
        try:
            self.client.close()
        except Exception as exc:
            logger.warning(
                "Threadline telemetry client shutdown failed (%s)",
                type(exc).__name__,
            )

    def _log_backend_response(self, response: httpx.Response) -> None:
        logger.debug(
            "Threadline backend response HTTP %s",
            response.status_code,
        )
