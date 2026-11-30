from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from threading import Event, Thread
import time
from uuid import uuid4

from src.core.sanitize import sanitize_error
from src.db.base import utcnow
from src.jobs.progress import JobProgressTracker
from src.jobs.service import JobService
from src.jobs.types import JobHandler, JobLeaseError, UnknownJobKindError
from src.logging_config import get_logger

logger = get_logger("worker")


class Worker:
    def __init__(
        self,
        service: JobService,
        *,
        worker_id: str | None = None,
        clock: Callable[[], datetime] = utcnow,
        heartbeat_interval: float = 60,
        progress_tracker: JobProgressTracker | None = None,
    ):
        self.service = service
        self.worker_id = worker_id or str(uuid4())
        self.clock = clock
        self.heartbeat_interval = heartbeat_interval
        self.progress_tracker = progress_tracker

    def run_once(
        self,
        handlers: dict[str, JobHandler],
        *,
        kinds: list[str] | None = None,
        exclude_kinds: set[str] | None = None,
    ) -> bool:
        job = self.service.claim(self.worker_id, self.clock(), kinds=kinds, exclude_kinds=exclude_kinds)
        if job is None:
            return False
        stop = Event()
        heartbeat_errors: list[Exception] = []

        def heartbeat() -> None:
            while not stop.wait(self.heartbeat_interval):
                try:
                    self.service.heartbeat(job.id, self.worker_id, self.clock())
                except Exception as error:
                    heartbeat_errors.append(error)
                    return

        thread = Thread(target=heartbeat, name=f"heartbeat-{job.id}", daemon=True)
        thread.start()
        started = time.perf_counter()
        logger.info("job.started id=%s kind=%s attempt=%s worker=%s", job.id, job.kind, job.attempt, self.worker_id)
        try:
            try:
                handler = handlers.get(job.kind)
                if handler is None:
                    raise UnknownJobKindError(f"No handler registered for job kind: {job.kind}")
                handler(job)
            finally:
                stop.set()
                thread.join()
            if heartbeat_errors:
                raise heartbeat_errors[0]
            self.service.succeed(job.id, self.worker_id)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            logger.info("job.succeeded id=%s kind=%s elapsed_ms=%s", job.id, job.kind, elapsed_ms)
        except Exception as error:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            logger.warning(
                "job.failed id=%s kind=%s attempt=%s elapsed_ms=%s error=%s",
                job.id,
                job.kind,
                job.attempt,
                elapsed_ms,
                sanitize_error(error),
            )
            try:
                self.service.fail(job.id, self.worker_id, error, self.clock())
            except JobLeaseError:
                pass
        finally:
            if self.progress_tracker is not None:
                self.progress_tracker.clear(job.id)
        return True
