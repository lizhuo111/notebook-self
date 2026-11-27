from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yt_dlp

from src.adapters.auth.platforms import PlatformSessionStore
from src.adapters.media import YtDlpMediaDownloader
from src.config import get_settings
from src.adapters.sources.base import (
    DiscoveryItem,
    DiscoveryPage,
    SourceError,
    SourceFetchError,
    SourceProfile,
    SourceUnavailableError,
)
from src.db.models import Content, Source


class YtDlpSourceAdapter:
    platform = ""
    hosts: tuple[str, ...] = ()
    older_stop_streak = 3

    def __init__(
        self,
        ydl_factory=None,
        media_downloader=None,
        session_store: PlatformSessionStore | None = None,
        *,
        older_stop_streak: int | None = None,
    ):
        self.ydl_factory = ydl_factory or yt_dlp.YoutubeDL
        self.session_store = session_store or PlatformSessionStore(get_settings().auth_dir)
        if older_stop_streak is not None:
            if older_stop_streak < 1:
                raise ValueError("older_stop_streak must be at least 1")
            self.older_stop_streak = older_stop_streak
        self.media_downloader = media_downloader or YtDlpMediaDownloader(
            ydl_factory=self.ydl_factory,
            platform=self.platform,
            session_store=self.session_store,
        )

    def _extract(self, url: str, *, flat: bool = False, limit: int | None = None):
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignoreerrors": True,
            "noplaylist": not flat,
            "socket_timeout": 20,
            "retries": 0,
            "extractor_retries": 0,
        }
        if flat:
            options["extract_flat"] = "discard_in_playlist"
        if limit is not None:
            options["playlistend"] = limit
        cookie_jar = self.session_store.cookie_jar(self.platform)
        if cookie_jar is not None:
            options["cookiejar"] = cookie_jar
        try:
            with self.ydl_factory(options) as ydl:
                info = ydl.extract_info(url, download=False)
                if info is None:
                    raise SourceUnavailableError("内容不可用、已删除或需要授权；可在“设置 / 平台登录”登录后重试，或改用手动导入")
                return info
        except yt_dlp.utils.DownloadError:
            raise SourceFetchError("平台拒绝访问或请求超时；可在“设置 / 平台登录”登录后重试，或改用手动导入") from None

    @staticmethod
    def _timestamp(info: dict) -> datetime | None:
        timestamp = info.get("timestamp")
        if isinstance(timestamp, (int, float)):
            return datetime.fromtimestamp(timestamp, UTC)
        return None

    def _canonical_video_url(self, info: dict) -> str:
        external_id = str(info.get("id") or "")
        if self.platform == "youtube" and external_id:
            return f"https://www.youtube.com/watch?v={external_id}"
        if self.platform == "bilibili" and external_id.startswith("BV"):
            return f"https://www.bilibili.com/video/{external_id}"
        return info.get("webpage_url") or info.get("original_url") or info.get("url") or ""

    def _to_item(self, info: dict) -> DiscoveryItem:
        external_id = str(info.get("id") or info.get("display_id") or self._canonical_video_url(info))
        content_type = "video" if info.get("_type", "video") == "video" else "non_video"
        live_status = info.get("live_status")
        raw_availability = info.get("availability")
        reason = None
        if content_type == "non_video":
            availability = "non_video"
        elif live_status == "is_live":
            availability = "live"
        elif live_status in {"is_upcoming", "post_live"}:
            availability = "upcoming"
        elif raw_availability not in {None, "public"}:
            availability = "private" if "private" in str(raw_availability) else "unavailable"
            reason = f"平台返回访问状态：{raw_availability}"
        elif self.platform == "bilibili" and info.get("formats"):
            availability = "available"
        elif live_status == "was_live" and not info.get("formats") and not info.get("url"):
            availability = "unavailable"
            reason = "回放没有可下载格式"
        elif raw_availability is None or live_status not in {"not_live", "was_live"}:
            availability = "unknown"
            reason = "缺少可靠的公开状态或直播状态"
        else:
            availability = "available"
        duration = info.get("duration")
        return DiscoveryItem(
            external_id=external_id,
            canonical_url=self._canonical_video_url(info),
            title=info.get("title") or external_id or "无标题内容",
            published_at=self._timestamp(info),
            content_type=content_type,
            availability=availability,
            availability_reason=reason,
            duration_ms=round(float(duration) * 1000) if isinstance(duration, (int, float)) else None,
            metadata={
                "channel_id": info.get("channel_id") or info.get("uploader_id"),
                "channel": info.get("channel") or info.get("uploader"),
                "channel_url": info.get("channel_url") or info.get("uploader_url"),
                "live_status": live_status,
            },
        )

    def profile(self, url: str) -> SourceProfile:
        info = self._extract(url, flat=True, limit=1)
        external_id = str(info.get("channel_id") or info.get("uploader_id") or info.get("id") or urlparse(url).path.rstrip("/").split("/")[-1])
        return SourceProfile(
            platform=self.platform,
            external_id=external_id,
            name=info.get("channel") or info.get("uploader") or info.get("title") or external_id,
            canonical_url=info.get("channel_url") or info.get("uploader_url") or info.get("webpage_url") or url,
            avatar_url=info.get("thumbnail"),
        )

    @classmethod
    def _entry_is_definitely_older(cls, entry: dict, since_utc: datetime) -> bool:
        timestamp = cls._timestamp(entry)
        if timestamp is not None:
            return timestamp < since_utc
        upload_date = entry.get("upload_date")
        if isinstance(upload_date, str) and len(upload_date) == 8 and upload_date.isdigit():
            try:
                day = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=UTC)
            except ValueError:
                return False
            # Leave a 2-day buffer for timezone offsets before skipping detail fetches.
            return day + timedelta(days=2) < since_utc
        return False

    def discover(self, source: Source, since: datetime, cursor: str | None = None) -> DiscoveryPage:
        since_utc = since.replace(tzinfo=UTC) if since.tzinfo is None else since.astimezone(UTC)
        info = self._extract(source.canonical_url, flat=True)
        entries = info.get("entries") or []
        items = []
        older_streak = 0
        for entry in entries:
            if not entry:
                continue
            if self._entry_is_definitely_older(entry, since_utc):
                older_streak += 1
                if older_streak >= self.older_stop_streak:
                    break
                continue
            entry_url = entry.get("webpage_url") or entry.get("original_url") or entry.get("url") or ""
            needs_detail = (
                entry.get("_type") != "video"
                or not isinstance(entry.get("timestamp"), (int, float))
                or entry.get("availability") is None
                or entry.get("live_status") is None
            )
            try:
                detailed = self._extract(entry_url, flat=False) if needs_detail else entry
                item = self._to_item(detailed)
            except SourceError as error:
                item = self._to_item(entry)
                item.availability = "unavailable"
                item.availability_reason = f"无法读取条目详情：{error.__class__.__name__}"
                item.metadata = {**item.metadata, "detail_error": True}
            if item.published_at is not None:
                published_utc = (
                    item.published_at.replace(tzinfo=UTC)
                    if item.published_at.tzinfo is None
                    else item.published_at.astimezone(UTC)
                )
                if published_utc < since_utc:
                    older_streak += 1
                    if older_streak >= self.older_stop_streak:
                        break
                    continue
                older_streak = 0
            if item.published_at is None and item.availability == "available":
                item.availability = "unknown_date"
                item.availability_reason = "缺少精确发布时间，无法判断是否在所选回溯范围内"
            items.append(item)
        return DiscoveryPage(items=items, next_cursor=None)

    def video(self, url: str) -> DiscoveryItem:
        return self._to_item(self._extract(url, flat=False))

    def download(self, content: Content, destination: Path) -> Path:
        return self.media_downloader.download(content.canonical_url, destination)


class YouTubeSourceAdapter(YtDlpSourceAdapter):
    platform = "youtube"
    hosts = ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")


class BilibiliSourceAdapter(YtDlpSourceAdapter):
    platform = "bilibili"
    hosts = ("bilibili.com", "www.bilibili.com", "m.bilibili.com", "b23.tv")
