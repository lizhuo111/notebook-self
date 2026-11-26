from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.config import get_settings


def make_engine(database_url: str, **engine_options):
    sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if sqlite else {}
    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True, **engine_options)
    if sqlite:
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
