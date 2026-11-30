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


def test_interactive_jobs_are_not_blocked_by_slow_downloads(tmp_path, monkeypatch):
    from src.db.base import Base
    from src.db.session import make_engine

    database_url = f"sqlite:///{tmp_path / 'isolated-pools.db'}"
    engine = make_engine(database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    settings = Settings(database_url=database_url, scheduler_poll_seconds=3600)
    services = build_services(settings=settings, session_factory=factory)
    principal = services.principal()
    services.job_service.enqueue(principal, "download", "slow-download")
    services.job_service.enqueue(principal, "brief", "urgent-brief")

    download_started = Event()
    release_download = Event()
    brief_finished = Event()

    def slow_download(_):
        download_started.set()
        release_download.wait(2)

    services.handlers = {
        "download": slow_download,
        "brief": lambda _: brief_finished.set(),
    }

    class Server:
        def run(self):
            try:
                assert download_started.wait(2), "下载任务未启动"
                assert brief_finished.wait(2), "慢下载阻塞了简报交互任务"
            finally:
                release_download.set()

    monkeypatch.setattr("main.build_services", lambda settings: services)
    monkeypatch.setattr("main.prepare_database", lambda settings: None)
    monkeypatch.setattr(
        "main.run_scheduler_loop",
        lambda scheduler, stop_event, poll_seconds, **kwargs: stop_event.wait(),
    )

    start_application(settings=settings, server_factory=lambda app, host, port: Server())
    with factory() as session:
        states = {(job.kind, job.status) for job in session.scalars(select(Job)).all()}
        assert states == {("download", "succeeded"), ("brief", "succeeded")}


def test_sqlite_file_engine_enables_wal_and_busy_timeout(tmp_path):
    from sqlalchemy import text

    from src.db.session import make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'wal.db'}")
    try:
        with engine.connect() as connection:
            journal_mode = connection.execute(text("PRAGMA journal_mode")).scalar_one()
            busy_timeout = connection.execute(text("PRAGMA busy_timeout")).scalar_one()
            foreign_keys = connection.execute(text("PRAGMA foreign_keys")).scalar_one()
        assert str(journal_mode).lower() == "wal"
        assert int(busy_timeout) >= 5000
        assert int(foreign_keys) == 1
    finally:
        engine.dispose()


def test_worker_threads_use_distinct_worker_ids_and_respect_local_concurrency(tmp_path):
    from main import build_worker_threads

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'workers.db'}",
        asr_provider="local",
        local_asr_concurrency=2,
    )
    services = build_services(settings=settings)
    captured_ids = []
    try:
        def capture(worker, handlers, stop_event, **kwargs):
            captured_ids.append((kwargs["name"], worker.worker_id))

        threads = build_worker_threads(services, Event(), capture)
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)
    finally:
        services.close()

    names = [name for name, _ in captured_ids]
    worker_ids = [worker_id for _, worker_id in captured_ids]
    assert set(names) == {"interactive", "discover", "general", "transcribe-1", "transcribe-2"}
    assert len(set(worker_ids)) == len(worker_ids) == 5


def test_runtime_health_self_heals_after_recovery():
    from src.services.health import RuntimeHealth

    health = RuntimeHealth()
    health.start("general")
    health.record_error("general", RuntimeError("transient lock"))
    degraded = health.snapshot()["general"]
    assert degraded["healthy"] is False
    assert degraded["consecutive_failures"] == 1
    assert "transient lock" in degraded["last_error"]

    # Two idle loops restore healthy flag, third clears stale error.
    health.record_success("general")
    assert health.snapshot()["general"]["healthy"] is True
    assert health.snapshot()["general"]["last_error"] == "transient lock"
    health.record_success("general")
    health.record_success("general")
    recovered = health.snapshot()["general"]
    assert recovered["healthy"] is True
    assert recovered["last_error"] is None
    assert recovered["consecutive_failures"] == 0


def test_logging_redacts_secrets_and_writes_rotating_file(tmp_path):
    import logging

    from src.logging_config import configure_logging, get_logger

    log_dir = tmp_path / "logs"
    root = configure_logging(log_dir, level=logging.INFO)
    logger = get_logger("test_redaction")
    secret = "sk-log-secret-never-expose"
    logger.warning("upstream failed api_key=%s Authorization: Bearer %s", secret, secret)
    for handler in root.handlers:
        handler.flush()

    log_text = (log_dir / "app.log").read_text(encoding="utf-8")
    assert secret not in log_text
    assert "[redacted]" in log_text



