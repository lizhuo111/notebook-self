from __future__ import annotations

import argparse
import json
from pathlib import Path
from threading import Event, Thread
from typing import Callable
from uuid import UUID

import uvicorn
from alembic import command
from alembic.config import Config as AlembicConfig

from src.bootstrap import ApplicationServices, build_services
from src.config import Settings, get_settings
from src.jobs.scheduler import Scheduler
from src.jobs.types import JobHandler
from src.jobs.worker import Worker
from src.services.legacy_import import LegacyImporter


def prepare_database(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.audio_dir.mkdir(parents=True, exist_ok=True)
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    config = AlembicConfig(str(Path(__file__).resolve().parent / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")


def run_worker_loop(worker: Worker, handlers: dict[str, JobHandler], stop_event: Event) -> None:
    while not stop_event.is_set():
        if not worker.run_once(handlers):
            stop_event.wait(0.25)


def run_scheduler_loop(scheduler: Scheduler, stop_event: Event, poll_seconds: float) -> None:
    from src.db.base import utcnow

    while not stop_event.is_set():
        scheduler.enqueue_due(utcnow())
        stop_event.wait(poll_seconds)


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
    prepare_database(settings)
    services = build_services(settings=settings)
    stop_event = Event()
    if server_factory is None:
        def server_factory(app, host, port):
            return uvicorn.Server(uvicorn.Config(app, host=host, port=port))

    from src.api.app import create_app

    app = create_app(services=services)
    server = server_factory(app, settings.host, settings.port)
    worker_thread = Thread(
        target=worker_runner,
        args=(services.worker, services.handlers, stop_event),
        name="insights-worker",
    )
    scheduler_thread = Thread(
        target=scheduler_runner,
        args=(services.scheduler, stop_event, settings.scheduler_poll_seconds),
        name="insights-scheduler",
    )
    worker_thread.start()
    scheduler_thread.start()
    try:
        server.run()
    finally:
        stop_event.set()
        worker_thread.join(timeout=5)
        scheduler_thread.join(timeout=5)
        services.close()


def worker_command(settings: Settings) -> None:
    prepare_database(settings)
    services = build_services(settings=settings)
    stop_event = Event()
    try:
        run_worker_loop(services.worker, services.handlers, stop_event)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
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
                if source.enabled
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
