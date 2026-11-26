from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from src.api.deps import get_current_principal
from src.db.base import Base
from src.db.models import Analysis, Content, LibraryItem, Source, Subscription, Transcript, Viewpoint
from src.services.legacy_import import LegacyImporter


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_legacy_import_is_read_only_complete_and_idempotent(tmp_path):
    legacy_path = tmp_path / "old.db"
    with sqlite3.connect(legacy_path) as connection:
        connection.execute(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, status TEXT, transcript TEXT, summary TEXT, created_at TIMESTAMP, author TEXT)"
        )
        connection.executemany(
            "INSERT INTO tasks (id, url, title, status, transcript, summary, created_at, author) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, "https://example.test/old-video", "旧视频", "completed", "原始转写第一段\n\n原始转写第二段", "历史摘要", "2024-01-01 08:00:00", None),
                (2, "https://example.test/old-article", "旧文章", "completed", "旧文章转写", "旧文章摘要", "2024-01-02 08:00:00", "已有作者"),
            ],
        )
    before = file_hash(legacy_path)
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with sessions() as session:
        principal = get_current_principal(session)

    first = LegacyImporter(sessions).import_file(principal, legacy_path)
    assert (first.imported, first.skipped) == (2, 0)
    assert file_hash(legacy_path) == before
    second = LegacyImporter(sessions).import_file(principal, legacy_path)
    assert (second.imported, second.skipped) == (0, 2)
    assert file_hash(legacy_path) == before

    with sessions() as session:
        contents = session.scalars(select(Content).order_by(Content.external_id)).all()
        assert len(contents) == 2
        by_title = {content.title: content for content in contents}
        old = by_title["旧视频"]
        assert old.canonical_url == "https://example.test/old-video"
        assert old.body_text == "原始转写第一段\n\n原始转写第二段"
        assert old.published_at == datetime(2024, 1, 1, 8, 0, tzinfo=UTC)
        assert old.published_at_estimated is True
        assert old.extra_metadata["legacy_created_at"] == "2024-01-01 08:00:00"
        assert old.owner_user_id == principal.user_id
        assert old.visibility == "private"
        source = session.get(Source, old.source_id)
        assert source.name == "历史导入"
        assert source.owner_user_id == principal.user_id
        subscription = session.scalar(select(Subscription).where(Subscription.source_id == source.id))
        assert subscription.enabled is False
        assert session.scalar(select(LibraryItem).where(LibraryItem.content_id == old.id)).user_id == principal.user_id
        transcript = session.scalar(select(Transcript).where(Transcript.content_id == old.id))
        assert transcript.text == "原始转写第一段\n\n原始转写第二段"
        assert transcript.segments == []
        analysis = session.scalar(select(Analysis).where(Analysis.content_id == old.id))
        assert analysis.summary == "历史摘要"
        assert analysis.provider == "legacy-import"
        assert session.scalars(select(Viewpoint)).all() == []
    engine.dispose()


def test_legacy_missing_created_at_is_explicitly_estimated(tmp_path):
    legacy_path = tmp_path / "old-without-date.db"
    with sqlite3.connect(legacy_path) as connection:
        connection.execute(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, url TEXT, title TEXT, transcript TEXT, summary TEXT, created_at TIMESTAMP)"
        )
        connection.execute(
            "INSERT INTO tasks VALUES (1, 'https://example.test/no-date', '无日期旧文', '正文', '摘要', NULL)"
        )
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with sessions() as session:
        principal = get_current_principal(session)

    result = LegacyImporter(sessions).import_file(principal, legacy_path)

    assert result.imported == 1
    with sessions() as session:
        content = session.scalar(select(Content))
        assert content.published_at is None
        assert content.published_at_estimated is True
    engine.dispose()
