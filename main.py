from __future__ import annotations

import argparse
import json
from pathlib import Path
from threading import Event, Thread
from typing import Callable
from uuid import UUID, uuid4

import uvicorn
from alembic import command
from alembic.config import Config as AlembicConfig

from src.bootstrap import ApplicationServices, build_services
from src.config import Settings, get_settings
from src.jobs.scheduler import Scheduler
from src.jobs.types import JobHandler
from src.jobs.worker import Worker
from src.logging_config import configure_logging, get_logger
from src.services.legacy_import import LegacyImporter

logger = get_logger("runtime")


def prepare_database(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    config = AlembicConfig(str(Path(__file__).resolve().parent / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")


def run_worker_loop(
    worker: Worker,
    handlers: dict[str, JobHandler],
    stop_event: Event,
    *,
    kinds: list[str] | None = None,
    exclude_kinds: set[str] | None = None,
    health=None,
    name: str = "general",
    retry_seconds: float = 1,
) -> None:
    if health is not None:
        health.start(name)
    try:
        while not stop_event.is_set():
            try:
                did_work = worker.run_once(handlers, kinds=kinds, exclude_kinds=exclude_kinds)
                if health is not None:
                    health.record_success(name, clear_last_error=bool(did_work))
                if not did_work:
                    stop_event.wait(0.25)
            except Exception as error:
                logger.warning("worker.loop_error pool=%s error=%s", name, error)
                if health is not None:
                    health.record_error(name, error)
                stop_event.wait(retry_seconds)
    finally:
        if health is not None:
            health.stop(name)


def run_scheduler_loop(
    scheduler: Scheduler,
    stop_event: Event,
    poll_seconds: float,
    *,
    health=None,
    retry_seconds: float = 1,
) -> None:
    from src.db.base import utcnow

    if health is not None:
        health.start("scheduler")
    try:
        while not stop_event.is_set():
            try:
                scheduler.enqueue_due(utcnow())
                if health is not None:
                    health.record_success("scheduler")
                stop_event.wait(poll_seconds)
            except Exception as error:
                logger.warning("scheduler.loop_error error=%s", error)
                if health is not None:
                    health.record_error("scheduler", error)
                stop_event.wait(retry_seconds)
    finally:
        if health is not None:
            health.stop("scheduler")


INTERACTIVE_JOB_KINDS = ("brief", "analyze")


def _worker_for_pool(services: ApplicationServices, pool_name: str) -> Worker:
    return Worker(
        services.job_service,
        worker_id=f"{pool_name}-{uuid4().hex[:12]}",
        clock=services.worker.clock,
        heartbeat_interval=services.worker.heartbeat_interval,
        progress_tracker=services.progress_tracker,
    )


def build_worker_threads(services: ApplicationServices, stop_event: Event, worker_runner: Callable) -> list[Thread]:
    threads = [
        Thread(
            target=worker_runner,
            args=(_worker_for_pool(services, "interactive"), services.handlers, stop_event),
            kwargs={
                "kinds": list(INTERACTIVE_JOB_KINDS),
                "health": services.health,
                "name": "interactive",
            },
            name="insights-interactive",
        ),
        Thread(
            target=worker_runner,
            args=(_worker_for_pool(services, "discover"), services.handlers, stop_event),
            kwargs={
                "kinds": ["discover"],
                "health": services.health,
                "name": "discover",
            },
            name="insights-discover",
        ),
        Thread(
            target=worker_runner,
            args=(_worker_for_pool(services, "general"), services.handlers, stop_event),
            kwargs={
                "exclude_kinds": {"transcribe", "discover", *INTERACTIVE_JOB_KINDS},
                "health": services.health,
                "name": "general",
            },
            name="insights-general",
        ),
    ]
    count = (
        services.settings.cloud_asr_concurrency
        if services.settings.asr_provider != "local"
        else services.settings.local_asr_concurrency
    )
    for index in range(count):
        pool_name = f"transcribe-{index + 1}"
        threads.append(Thread(
            target=worker_runner,
            args=(_worker_for_pool(services, pool_name), services.handlers, stop_event),
            kwargs={"kinds": ["transcribe"], "health": services.health, "name": pool_name},
            name=f"insights-{pool_name}",
        ))
    return threads


def drain_jobs(services: ApplicationServices) -> None:
    while services.worker.run_once(services.handlers):
        pass


def start_application(
    *,
    settings: Settings | None = None,
    server_factory: Callable | None = None,
    worker_runner: Callable = run_worker_loop,
    scheduler_runner: Callable = run_scheduler_loop,
) -> None:
    settings = settings or get_settings()
    configure_logging(settings.data_dir / "logs")
    prepare_database(settings)
    services = build_services(settings=settings)
    stop_event = Event()
    if server_factory is None:
        def server_factory(app, host, port):
            return uvicorn.Server(uvicorn.Config(app, host=host, port=port))

    from src.api.app import create_app

    app = create_app(services=services)
    server = server_factory(app, settings.host, settings.port)
    worker_threads = build_worker_threads(services, stop_event, worker_runner)
    scheduler_thread = Thread(
        target=scheduler_runner,
        args=(services.scheduler, stop_event, settings.scheduler_poll_seconds),
        kwargs={"health": services.health},
        name="insights-scheduler",
    )
    for thread in [*worker_threads, scheduler_thread]:
        thread.start()
    try:
        server.run()
    finally:
        stop_event.set()
        for thread in [*worker_threads, scheduler_thread]:
            thread.join(timeout=5)
        services.close()


def worker_command(settings: Settings) -> None:
    prepare_database(settings)
    services = build_services(settings=settings)
    stop_event = Event()
    threads = build_worker_threads(services, stop_event, run_worker_loop)
    for thread in threads:
        thread.start()
    try:
        while not stop_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        stop_event.set()
        for thread in threads:
            thread.join(timeout=5)
        services.close()


def sync_command(settings: Settings, subscription_id: UUID | None) -> None:
    prepare_database(settings)
    services = build_services(settings=settings)
    try:
        principal = services.principal()
        if subscription_id is not None:
            jobs = [services.source_service.sync_subscription(principal, subscription_id)]
        else:
            jobs = [
                services.source_service.sync_subscription(principal, source.subscription_id)
                for source in services.source_service.list_sources(principal)
                if source.enabled and source.syncable and source.subscription_id is not None
            ]
        drain_jobs(services)
        print(json.dumps({
            "queued_sync_jobs": [str(job.id) for job in jobs],
            "jobs": [
                {"id": str(job.id), "kind": job.kind, "status": job.status, "last_error": job.last_error}
                for job in services.content_query_service.list_jobs(principal)
            ],
        }, ensure_ascii=False))
    finally:
        services.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="本地政经观点追踪工具")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("start", help="启动回环 API、一个 worker 和每日调度器")
    subparsers.add_parser("worker", help="独立运行持久任务 worker")
    sync = subparsers.add_parser("sync", help="立即同步全部或指定订阅，并处理当前可运行任务")
    sync.add_argument("--subscription-id", type=UUID)
    legacy = subparsers.add_parser("import-legacy", help="只读导入旧 data/app.db；不会在启动时自动执行")
    legacy.add_argument("path", type=Path)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    if args.command == "start":
        start_application(settings=settings)
    elif args.command == "worker":
        worker_command(settings)
    elif args.command == "sync":
        sync_command(settings, args.subscription_id)
    else:
        prepare_database(settings)
        services = build_services(settings=settings)
        try:
            result = LegacyImporter(services.session_factory).import_file(services.principal(), args.path)
            print(json.dumps({"imported": result.imported, "skipped": result.skipped}, ensure_ascii=False))
        finally:
            services.close()


if __name__ == "__main__":
    main()
