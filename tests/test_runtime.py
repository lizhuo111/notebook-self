from __future__ import annotations

from threading import Event, Lock

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from main import run_scheduler_loop, run_worker_loop, start_application
from src.bootstrap import build_services
from src.config import Settings
from src.db.models import Job


def test_cloud_transcriptions_use_bounded_pool_without_blocking_other_jobs(tmp_path, monkeypatch):
    from src.db.base import Base
    from src.db.session import make_engine

    database_url = f"sqlite:///{tmp_path / 'cloud-workers.db'}"
    engine = make_engine(database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings = Settings(
        database_url=database_url,
        asr_provider="openai",
        cloud_asr_concurrency=2,
        scheduler_poll_seconds=3600,
    )
    services = build_services(settings=settings, session_factory=factory)
    principal = services.principal()
    for number in range(2):
        services.job_service.enqueue(principal, "transcribe", f"cloud-{number}")
    services.job_service.enqueue(principal, "download", "independent-download")
    release = Event()
    both_started = Event()
    download_started = Event()
    transcriptions_done = Event()
    lock = Lock()
    active = 0
    maximum_active = 0
    finished = 0

    def transcribe(_):
        nonlocal active, maximum_active, finished
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
            if active == 2:
                both_started.set()
        try:
            release.wait(2)
        finally:
            with lock:
                active -= 1
                finished += 1
                if finished == 2:
                    transcriptions_done.set()

    services.handlers = {"transcribe": transcribe, "download": lambda _: download_started.set()}

    class Server:
        def run(self):
            try:
                assert both_started.wait(2), "两个云端转写没有并行执行"
                assert download_started.wait(2), "云端转写阻塞了普通下载任务"
                release.set()
                assert transcriptions_done.wait(2)
            finally:
                release.set()

    monkeypatch.setattr("main.build_services", lambda settings: services)
    monkeypatch.setattr("main.prepare_database", lambda settings: None)
    monkeypatch.setattr(
        "main.run_scheduler_loop",
        lambda scheduler, stop_event, poll_seconds, **kwargs: stop_event.wait(),
    )

    start_application(settings=settings, server_factory=lambda app, host, port: Server())

    assert maximum_active == 2
    with factory() as session:
        states = [(job.kind, job.status, job.last_error) for job in session.scalars(select(Job).order_by(Job.kind, Job.id)).all()]
        assert states == [
            ("download", "succeeded", None),
            ("transcribe", "succeeded", None),
            ("transcribe", "succeeded", None),
        ]


def test_worker_supervision_recovers_after_transient_failure():
    from src.services.health import RuntimeHealth

    class UnstableWorker:
        def __init__(self):
            self.calls = 0

        def run_once(self, handlers, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary database failure")
            stop.set()
            return False

    stop = Event()
    health = RuntimeHealth()
    worker = UnstableWorker()
    run_worker_loop(worker, {}, stop, health=health, name="general", retry_seconds=0.001)

    assert worker.calls == 2
    state = health.snapshot()["general"]
    assert state["running"] is False
    assert "temporary database failure" in state["last_error"]


def test_scheduler_supervision_recovers_after_transient_failure():
    from src.services.health import RuntimeHealth

    class UnstableScheduler:
        def __init__(self):
            self.calls = 0

        def enqueue_due(self, now):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporary scheduler failure")
            stop.set()

    stop = Event()
    health = RuntimeHealth()
    scheduler = UnstableScheduler()
    run_scheduler_loop(scheduler, stop, 0.001, health=health, retry_seconds=0.001)

    assert scheduler.calls == 2
    state = health.snapshot()["scheduler"]
    assert state["running"] is False
    assert "temporary scheduler failure" in state["last_error"]
