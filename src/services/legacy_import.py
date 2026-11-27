from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.db.base import utcnow
from src.db.models import Analysis, Content, LibraryItem, Source, Subscription, Transcript
from src.db.session import get_default_session_factory
from src.schemas.auth import Principal


@dataclass(frozen=True)
class LegacyImportResult:
    imported: int
    skipped: int


class LegacyImporter:
    def __init__(self, session_factory: sessionmaker[Session] | None = None):
        self.session_factory = session_factory or get_default_session_factory()

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _rows(path: Path) -> list[sqlite3.Row]:
        resolved = path.expanduser().resolve(strict=True)
        if not resolved.is_file():
            raise ValueError("旧数据库路径不是文件")
        connection = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
        try:
            connection.execute("PRAGMA query_only = ON")
            connection.row_factory = sqlite3.Row
            columns = {row[1] for row in connection.execute("PRAGMA table_info(tasks)")}
            required = {"id", "url", "title", "transcript", "summary", "created_at"}
            if not required.issubset(columns):
                raise ValueError("旧数据库缺少兼容的 tasks 表字段")
            author = ", author" if "author" in columns else ", NULL AS author"
            return connection.execute(
                f"SELECT id, url, title, transcript, summary, created_at{author} FROM tasks ORDER BY id"
            ).fetchall()
        finally:
            connection.close()

    def _source(self, session: Session, principal: Principal, author: str) -> Source:
        source = session.scalar(
            select(Source).where(
                Source.platform == "legacy",
                Source.owner_user_id == principal.user_id,
                Source.name == author,
                Source.visibility == "private",
            )
        )
        if source is None:
            source = Source(
                platform="legacy",
                external_id=self._hash(f"{principal.user_id}:{author}"),
                canonical_url=f"legacy:source/{principal.user_id}/{self._hash(author)}",
                name=author,
                visibility="private",
                owner_user_id=principal.user_id,
            )
            session.add(source)
            session.flush()
        subscription = session.scalar(
            select(Subscription).where(Subscription.user_id == principal.user_id, Subscription.source_id == source.id)
        )
        if subscription is None:
            session.add(Subscription(
                user_id=principal.user_id,
                source_id=source.id,
                group_name="历史导入",
                enabled=False,
            ))
        return source

    def import_file(self, principal: Principal, path: str | Path) -> LegacyImportResult:
        rows = self._rows(Path(path))
        imported = 0
        skipped = 0
        for row in rows:
            now = utcnow()
            legacy_key = self._hash(f"{Path(path).expanduser().resolve()}:{row['id']}")
            content_hash = self._hash(f"{principal.user_id}:{legacy_key}")
            with self.session_factory() as session:
                content = session.scalar(
                    select(Content).where(
                        Content.platform == "legacy",
                        Content.owner_user_id == principal.user_id,
                        Content.content_hash == content_hash,
                        Content.visibility == "private",
                    )
                )
                if content is not None:
                    skipped += 1
                    continue
                source = self._source(session, principal, (row["author"] or "").strip() or "历史导入")
                body = row["transcript"] or ""
                created_at = datetime.fromisoformat(str(row["created_at"])) if row["created_at"] else None
                if created_at is not None and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=UTC)
                content = Content(
                    source_id=source.id,
                    platform="legacy",
                    external_id=f"{principal.user_id}:{legacy_key}",
                    canonical_url=row["url"] or f"legacy:task/{row['id']}",
                    title=(row["title"] or "").strip() or f"历史内容 {row['id']}",
                    content_type="article",
                    published_at=created_at,
                    published_at_estimated=True,
                    imported_at=now,
                    body_text=body,
                    content_hash=content_hash,
                    visibility="private",
                    owner_user_id=principal.user_id,
                    extra_metadata={
                        "paragraphs": [part.strip() for part in body.split("\n\n") if part.strip()],
                        "legacy_created_at": row["created_at"],
                    },
                )
                session.add(content)
                session.flush()
                session.add(LibraryItem(user_id=principal.user_id, content_id=content.id, added_at=now))
                session.add(Transcript(
                    content_id=content.id,
                    text=body,
                    provider="legacy-import",
                    model="original-text-without-timestamps",
                    language=None,
                    input_hash=self._hash(body),
                ))
                if row["summary"] is not None:
                    session.add(Analysis(
                        user_id=principal.user_id,
                        content_id=content.id,
                        summary=row["summary"],
                        provider="legacy-import",
                        model="original-summary",
                        prompt_version="legacy",
                        schema_version="legacy",
                        input_hash=content_hash,
                    ))
                session.commit()
                imported += 1
        return LegacyImportResult(imported=imported, skipped=skipped)
