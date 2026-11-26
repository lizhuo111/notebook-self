from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from src.adapters.articles.base import ArticleDocument, ArticleExtractionError, ArticleExtractor
from src.adapters.articles.wechat import WeChatArticleExtractor, local_paragraphs
from src.db.base import utcnow
from src.db.models import Content, Job, LibraryItem, Source
from src.db.session import SessionLocal
from src.jobs.service import JobService
from src.schemas.auth import Principal


class ImportService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        extractor: ArticleExtractor | None = None,
        job_service: JobService | None = None,
    ):
        self.session_factory = session_factory
        self.extractor = extractor or WeChatArticleExtractor()
        self.job_service = job_service or JobService(session_factory)

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _public_source(self, session: Session, author: str) -> Source:
        external_id = self._hash(author)
        source = session.scalar(
            select(Source).where(
                Source.platform == "wechat",
                Source.external_id == external_id,
                Source.visibility == "public",
            )
        )
        if source is None:
            source = Source(
                platform="wechat",
                external_id=external_id,
                canonical_url="https://mp.weixin.qq.com/",
                name=author,
                visibility="public",
            )
            session.add(source)
            session.flush()
        return source

    @staticmethod
    def _private_source(session: Session, principal: Principal, name: str) -> Source:
        source = session.scalar(
            select(Source).where(
                Source.platform == "local",
                Source.owner_user_id == principal.user_id,
                Source.name == name,
                Source.visibility == "private",
            )
        )
        if source is None:
            source = Source(
                platform="local",
                external_id=f"private:{principal.user_id}:{hashlib.sha256(name.encode('utf-8')).hexdigest()}",
                canonical_url=f"local:source/{principal.user_id}",
                name=name,
                visibility="private",
                owner_user_id=principal.user_id,
            )
            session.add(source)
            session.flush()
        return source

    @staticmethod
    def _ensure_library(session: Session, principal: Principal, content: Content, now: datetime) -> None:
        membership = session.scalar(
            select(LibraryItem).where(
                LibraryItem.user_id == principal.user_id,
                LibraryItem.content_id == content.id,
            )
        )
        if membership is None:
            session.add(LibraryItem(user_id=principal.user_id, content_id=content.id, added_at=now))

    def _save(
        self,
        session: Session,
        principal: Principal,
        source: Source,
        *,
        external_id: str,
        canonical_url: str,
        title: str,
        paragraphs: list[str],
        published_at: datetime | None,
        visibility: str,
        content_hash: str,
        now: datetime,
    ) -> Content:
        content = session.scalar(
            select(Content).where(
                Content.platform == source.platform,
                Content.external_id == external_id,
                Content.visibility == "public",
            )
            if visibility == "public"
            else select(Content).where(
                Content.owner_user_id == principal.user_id,
                Content.content_hash == content_hash,
                Content.visibility == "private",
            )
        )
        if content is None:
            content = Content(
                source_id=source.id,
                platform=source.platform,
                external_id=external_id,
                canonical_url=canonical_url,
                imported_at=now,
                visibility=visibility,
                owner_user_id=principal.user_id if visibility == "private" else None,
                content_hash=content_hash,
            )
            session.add(content)
        body_text = "\n\n".join(paragraphs)
        if content.id is not None and visibility == "public" and content.body_text != body_text:
            raise ArticleExtractionError("公众号原文已变化；为避免既有观点证据失配，请使用本地文章导入保存新文本")
        content.title = title
        content.content_type = "article"
        content.body_text = body_text
        content.published_at = published_at or now
        content.published_at_estimated = published_at is None
        content.extra_metadata = {"paragraphs": paragraphs}
        content.availability = "available"
        session.flush()
        self._ensure_library(session, principal, content, now)
        return content

    def _analyze(self, principal: Principal, content: Content) -> Job:
        return self.job_service.enqueue(principal, "analyze", f"analyze:{content.id}", content_id=content.id)

    def import_wechat(self, principal: Principal, url: str) -> Content:
        if urlparse(url).scheme != "https" or urlparse(url).hostname != "mp.weixin.qq.com":
            raise ArticleExtractionError("请输入有效的 https://mp.weixin.qq.com 公众号文章链接")
        document = self.extractor.extract(url)
        now = utcnow()
        with self.session_factory() as session:
            source = self._public_source(session, document.author)
            content = self._save(
                session,
                principal,
                source,
                external_id=self._hash(document.url),
                canonical_url=document.url,
                title=document.title,
                paragraphs=document.paragraphs,
                published_at=document.published_at,
                visibility="public",
                content_hash=self._hash(document.url),
                now=now,
            )
            session.commit()
        self._analyze(principal, content)
        return content

    def import_local(
        self,
        principal: Principal,
        filename: str,
        text: str,
        source_name: str,
        source_url: str | None = None,
        published_at: datetime | None = None,
    ) -> Content:
        paragraphs = local_paragraphs(text, filename)
        if not paragraphs:
            raise ArticleExtractionError("本地文件没有可导入的正文，请提供 UTF-8 HTML 或文本")
        source_name = source_name.strip() or "个人材料"
        body_text = "\n\n".join(paragraphs)
        content_hash = self._hash(body_text)
        now = utcnow()
        with self.session_factory() as session:
            source = self._private_source(session, principal, source_name)
            content = self._save(
                session,
                principal,
                source,
                external_id=f"{principal.user_id}:{content_hash}",
                canonical_url=source_url or f"local:import/{principal.user_id}/{content_hash}",
                title=Path(filename).stem or "本地文章",
                paragraphs=paragraphs,
                published_at=published_at,
                visibility="private",
                content_hash=content_hash,
                now=now,
            )
            session.commit()
        self._analyze(principal, content)
        return content

    def get_for_principal(self, principal: Principal, content_id: UUID) -> Content | None:
        with self.session_factory() as session:
            return session.scalar(
                select(Content)
                .join(LibraryItem, LibraryItem.content_id == Content.id)
                .join(Source, Source.id == Content.source_id)
                .where(
                    Content.id == content_id,
                    LibraryItem.user_id == principal.user_id,
                    or_(Content.visibility == "public", Content.owner_user_id == principal.user_id),
                    or_(Source.visibility == "public", Source.owner_user_id == principal.user_id),
                )
            )
