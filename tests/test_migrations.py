from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys

from sqlalchemy import create_engine, inspect


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "users", "sources", "subscriptions", "contents", "library_items",
    "media_assets", "transcripts", "transcript_segments", "analyses",
    "viewpoints", "evidence", "jobs", "daily_briefs",
}


def file_digest(path: Path):
    if not path.exists():
        return None
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def run_alembic(database_url: str, command: str, revision: str):
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["PYTHONPATH"] = str(ROOT)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), command, revision],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr[-4000:]


def test_migration_upgrade_downgrade_upgrade_preserves_legacy_database(tmp_path):
    database_path = tmp_path / "migration.db"
    database_url = f"sqlite+pysqlite:///{database_path.as_posix()}"
    legacy_path = ROOT.parent.parent / "data" / "app.db"
    legacy_before = file_digest(legacy_path)

    run_alembic(database_url, "upgrade", "head")
    engine = create_engine(database_url)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    assert not inspect(engine).has_table("viewpoint_versions")
    engine.dispose()

    run_alembic(database_url, "downgrade", "base")
    engine = create_engine(database_url)
    assert "contents" not in inspect(engine).get_table_names()
    engine.dispose()

    run_alembic(database_url, "upgrade", "head")
    engine = create_engine(database_url)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    engine.dispose()
    assert file_digest(legacy_path) == legacy_before


def test_migrated_sqlite_database_enforces_evidence_foreign_keys(tmp_path):
    from uuid import uuid4

    import pytest
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session

    from src.db.models import TranscriptSegment
    from src.db.session import make_engine

    database_url = f"sqlite+pysqlite:///{(tmp_path / 'foreign-keys.db').as_posix()}"
    run_alembic(database_url, "upgrade", "head")
    engine = make_engine(database_url)
    with Session(engine) as session:
        session.add(TranscriptSegment(transcript_id=uuid4(), index=0, start_ms=0, end_ms=100, text="孤儿证据"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    engine.dispose()
