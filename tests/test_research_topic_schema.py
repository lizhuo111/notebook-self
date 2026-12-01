from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from src.db.models import Analysis, LibraryItem, ResearchTopic, Viewpoint, ViewpointTopic
from src.services.content_queries import ContentQueryService


def _alembic_config(db_url: str) -> Config:
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_creates_research_topics_and_cancels_queued_brief_jobs(tmp_path, monkeypatch):
    db_path = tmp_path / "migration.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = _alembic_config(db_url)

    command.upgrade(cfg, "20261130_02")

    engine = create_engine(db_url)
    user_id = uuid4().hex
    job_id = uuid4().hex
    now = datetime.now(UTC).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, display_name, is_local, created_at) "
                "VALUES (:id, 'Local User', 1, :now)"
            ),
            {"id": user_id, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO jobs (id, user_id, kind, status, idempotency_key, payload, attempt, run_after, created_at, updated_at) "
                "VALUES (:id, :uid, 'brief', 'queued', 'brief:test', '{}', 0, :now, :now, :now)"
            ),
            {"id": job_id, "uid": user_id, "now": now},
        )
    engine.dispose()

    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    insp = inspect(engine)
    assert insp.has_table("research_topics")
    assert insp.has_table("viewpoint_topics")
    assert insp.has_table("daily_briefs")
    analysis_cols = {col["name"] for col in insp.get_columns("analyses")}
    assert "core_takeaway" in analysis_cols

    with engine.connect() as conn:
        status_row = conn.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}).scalar_one()
    assert status_row == "cancelled"
    engine.dispose()

    command.downgrade(cfg, "20261130_02")
    engine = create_engine(db_url)
    insp = inspect(engine)
    assert not insp.has_table("research_topics")
    assert not insp.has_table("viewpoint_topics")
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    assert inspect(engine).has_table("research_topics")
    engine.dispose()


def test_deleting_content_cleans_viewpoint_topics_without_sqlite_fk_pragma(
    principal_factory,
    content_factory,
    engine,
):
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with session_factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=content.id,
            summary="summary",
            core_takeaway="core takeaway",
            provider="test",
            model="test-model",
            prompt_version="v1",
            schema_version="v1",
            input_hash="h" * 64,
        )
        session.add(analysis)
        session.flush()
        vp = Viewpoint(
            analysis_id=analysis.id,
            user_id=principal.user_id,
            content_id=content.id,
            type="interpretation",
            topic_key="topic",
            topic_label="Topic",
            statement="statement",
            position=0,
        )
        topic = ResearchTopic(
            user_id=principal.user_id,
            name="A股流动性",
            normalized_name="a股流动性",
            description="两融、央行流动性",
        )
        session.add_all([vp, topic])
        session.flush()
        session.add(
            ViewpointTopic(
                user_id=principal.user_id,
                viewpoint_id=vp.id,
                topic_id=topic.id,
                assigned_by="user",
                excluded=False,
            )
        )
        session.commit()

    query_service = ContentQueryService(session_factory)
    query_service.delete_content(principal, content.id)

    with session_factory() as session:
        remaining = session.scalars(select(ViewpointTopic)).all()
        assert remaining == []
