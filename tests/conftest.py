from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.api.deps import get_current_principal
from src.db.base import Base
from src.db.models import Content, Source, User


@pytest.fixture()
def engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session(engine):
    with Session(engine, expire_on_commit=False) as db:
        yield db


@pytest.fixture()
def principal_factory(session):
    def create():
        return get_current_principal(session)

    return create


@pytest.fixture()
def user_factory(session):
    def create(display_name="Other User"):
        user = User(display_name=display_name, is_local=False)
        session.add(user)
        session.flush()
        return user

    return create


@pytest.fixture()
def source_factory(session):
    def create(**overrides):
        values = {
            "platform": "youtube",
            "external_id": uuid4().hex,
            "canonical_url": f"https://video.test/{uuid4().hex}",
            "name": "宏观观察站",
            "visibility": "public",
        }
        values.update(overrides)
        source = Source(**values)
        session.add(source)
        session.flush()
        return source

    return create


@pytest.fixture()
def content_factory(session, source_factory):
    def create(source=None, **overrides):
        source = source or source_factory()
        values = {
            "source_id": source.id,
            "platform": source.platform,
            "external_id": uuid4().hex,
            "canonical_url": f"https://video.test/watch/{uuid4().hex}",
            "title": "测试内容",
            "content_type": "video",
            "published_at": datetime(2026, 11, 26, 1, 0, tzinfo=UTC),
            "published_at_estimated": False,
            "imported_at": datetime(2026, 11, 26, 2, 0, tzinfo=UTC),
            "content_hash": uuid4().hex,
            "visibility": source.visibility,
            "owner_user_id": source.owner_user_id,
        }
        values.update(overrides)
        content = Content(**values)
        session.add(content)
        session.flush()
        return content

    return create
