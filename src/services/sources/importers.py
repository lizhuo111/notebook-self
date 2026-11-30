from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from src.adapters.sources.base import SourceError, SourceUnavailableError
from src.adapters.sources.registry import SourceRegistry, UnsupportedSourceError
from src.db.base import utcnow
from src.db.models import Content
from src.schemas.auth import Principal
from src.services.sources.store import SourceContentStore, ZhihuAnswersImportResult


class MediaImportService:
    """Handles one-off video, article, and Zhihu answer imports."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        registry: SourceRegistry,
        store: SourceContentStore,
    ):
        self.session_factory = session_factory
        self.registry = registry
        self.store = store

    def import_video(
        self,
        principal: Principal,
        url: str,
        *,
        asr_provider: str | None = None,
    ) -> Content:
        adapter = self.registry.for_url(url)
        item = adapter.video(url)
        content, _ = self.store.store_item(
            principal,
            adapter,
            None,
            item,
            utcnow(),
            asr_provider=asr_provider,
            restore_deleted=True,
        )
        return content

    def import_article(self, principal: Principal, url: str) -> Content:
        adapter = self.registry.for_url(url)
        article = getattr(adapter, "article", None)
        if not callable(article):
            raise UnsupportedSourceError("该来源不支持单篇文章导入")
        item = article(url)
        content, _ = self.store.store_item(principal, adapter, None, item, utcnow(), restore_deleted=True)
        return content

    def import_zhihu_answers(self, principal: Principal, name: str, limit: int = 20) -> ZhihuAnswersImportResult:
        if not 1 <= limit <= 100:
            raise ValueError("本次知乎回答导入数量必须在 1 到 100 之间")
        adapter = self.registry.for_platform("zhihu")
        resolve_profile = getattr(adapter, "resolve_profile", None)
        if not callable(resolve_profile):
            raise UnsupportedSourceError("当前知乎适配器不支持按昵称导入")
        profile = resolve_profile(name)
        with self.session_factory() as session:
            source = self.store.get_or_create_source(session, profile)
            session.commit()
        result = ZhihuAnswersImportResult(source=source)
        now = utcnow()
        cursor = None
        seen_cursors = set()
        while len(result.items) + len(result.errors) < limit:
            page = adapter.discover(source, datetime.min.replace(tzinfo=UTC), cursor=cursor)
            for item in page.items:
                if len(result.items) + len(result.errors) >= limit:
                    break
                try:
                    content, _ = self.store.store_item(principal, adapter, source, item, now)
                    if content.availability != "available":
                        raise SourceUnavailableError(content.availability_reason or "回答当前不可导入")
                except SourceError as error:
                    result.errors.append({"url": item.canonical_url, "error": str(error)})
                else:
                    result.items.append(content)
            next_cursor = page.next_cursor
            if next_cursor is None or next_cursor == cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return result
