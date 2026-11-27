from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings


def make_engine(database_url: str, **engine_options) -> Engine:
    sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False, "timeout": 30} if sqlite else {}
    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True, **engine_options)
    if sqlite:
        is_memory = ":memory:" in database_url or "mode=memory" in database_url

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()
    return engine


def make_session_factory(database_url: str, **engine_options) -> tuple[Engine, sessionmaker[Session]]:
    engine = make_engine(database_url, **engine_options)
    return engine, sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


@lru_cache(maxsize=1)
def get_default_engine() -> Engine:
    return make_engine(get_settings().database_url)


@lru_cache(maxsize=1)
def get_default_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_default_engine(), class_=Session, expire_on_commit=False)


def reset_default_engine() -> None:
    if get_default_engine.cache_info().currsize:
        get_default_engine().dispose()
    get_default_session_factory.cache_clear()
    get_default_engine.cache_clear()


def get_session(request: Request) -> Generator[Session, None, None]:
    factory = getattr(request.app.state, "session_factory", None) or get_default_session_factory()
    with factory() as session:
        yield session


def __getattr__(name: str) -> Any:
    if name == "engine":
        return get_default_engine()
    if name == "SessionLocal":
        return get_default_session_factory()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
