from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
import re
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
    discover_page_size = 30
    bypass_proxy = False

    def __init__(
        self,
        ydl_factory=None,
        media_downloader=None,
        session_store: PlatformSessionStore | None = None,
        *,
        older_stop_streak: int | None = None,
        discover_page_size: int | None = None,
    ):
        self.ydl_factory = ydl_factory or yt_dlp.YoutubeDL
        self.session_store = session_store or PlatformSessionStore(get_settings().auth_dir)
        self._active_slice: tuple[int, int] | None = None
        if older_stop_streak is not None:
            if older_stop_streak < 1:
                raise ValueError("older_stop_streak must be at least 1")
            self.older_stop_streak = older_stop_streak
        if discover_page_size is not None:
            if discover_page_size < 1:
                raise ValueError("discover_page_size must be at least 1")
            self.discover_page_size = discover_page_size
        self.media_downloader = media_downloader or YtDlpMediaDownloader(
            ydl_factory=self.ydl_factory,
            platform=self.platform,
            session_store=self.session_store,
        )

    @staticmethod
    def _classify_download_error(error: BaseException, platform: str) -> SourceError:
        message = str(error).lower()
        if "412" in message or "blocked by server" in message:
            platform_hint = "可在“设置 / 平台登录”扫码连接哔哩哔哩后重试" if platform == "bilibili" else "可在“设置 / 平台登录”登录后重试"
            return SourceFetchError(f"平台触发风控拦截（HTTP 412）；{platform_hint}，或改用手动导入")
        if any(marker in message for marker in ("404", "not exist", "deleted", "private video", "video unavailable")):
            return SourceUnavailableError("内容不可用、已删除或需要授权；可在“设置 / 平台登录”登录后重试，或改用手动导入")
        if any(marker in message for marker in ("ssl", "unexpected_eof", "timed out", "connection")):
            return SourceFetchError("网络连接平台失败或超时，请检查网络或代理设置后重试，或改用手动导入")
        return SourceFetchError("平台拒绝访问或请求超时；可在“设置 / 平台登录”登录后重试，或改用手动导入")

    def _extract(self, url: str, *, flat: bool = False, limit: int | None = None):
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignoreerrors": False,
            "noplaylist": not flat,
            "socket_timeout": 20,
            "retries": 0,
            "extractor_retries": 0,
        }
        if self.bypass_proxy:
            options["proxy"] = ""
        if flat:
            options["extract_flat"] = "discard_in_playlist"
            if limit is None and self._active_slice is not None:
                options["playliststart"], options["playlistend"] = self._active_slice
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
        except yt_dlp.utils.DownloadError as error:
            raise self._classify_download_error(error, self.platform) from None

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

    def _canonical_profile_url(self, url: str, external_id: str, info: dict) -> str:
        return info.get("channel_url") or info.get("uploader_url") or info.get("webpage_url") or url

    def _discover_url(self, source: Source) -> str:
        return source.canonical_url

    def profile(self, url: str) -> SourceProfile:
        info = self._extract(url, flat=True, limit=1)
        external_id = str(info.get("channel_id") or info.get("uploader_id") or info.get("id") or urlparse(url).path.rstrip("/").split("/")[-1])
        name = info.get("channel") or info.get("uploader") or info.get("title")
        avatar_url = info.get("thumbnail")
        if not name:
            entries = list(info.get("entries") or [])
            first = next((entry for entry in entries if isinstance(entry, dict)), None)
            if first is not None:
                name = first.get("channel") or first.get("uploader")
                first_url = first.get("webpage_url") or first.get("original_url") or first.get("url")
                if not name and first_url:
                    try:
                        detailed = self._extract(first_url, flat=False)
                        name = detailed.get("channel") or detailed.get("uploader")
                        avatar_url = avatar_url or detailed.get("channel_avatar_url") or detailed.get("thumbnail")
                    except SourceError:
                        pass
        return SourceProfile(
            platform=self.platform,
            external_id=external_id,
            name=name or external_id,
            canonical_url=self._canonical_profile_url(url, external_id, info),
            avatar_url=avatar_url,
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
        offset = int(cursor) if cursor is not None and cursor.isdigit() else 0
        self._active_slice = (offset + 1, offset + self.discover_page_size)
        try:
            info = self._extract(self._discover_url(source), flat=True)
        finally:
            self._active_slice = None
        entries = info.get("entries") or []
        items = []
        older_streak = 0
        raw_count = 0
        stopped_early = False
        for entry in entries:
            if not entry:
                continue
            raw_count += 1
            if entry.get("_type") == "playlist":
                continue
            if self._entry_is_definitely_older(entry, since_utc):
                older_streak += 1
                if older_streak >= self.older_stop_streak:
                    stopped_early = True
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
                        stopped_early = True
                        break
                    continue
                older_streak = 0
            if item.published_at is None and item.availability == "available":
                item.availability = "unknown_date"
                item.availability_reason = "缺少精确发布时间，无法判断是否在所选回溯范围内"
            items.append(item)
        next_cursor = None if (stopped_early or raw_count < self.discover_page_size) else str(offset + raw_count)
        return DiscoveryPage(items=items, next_cursor=next_cursor)

    def video(self, url: str) -> DiscoveryItem:
        return self._to_item(self._extract(url, flat=False))

    def download(self, content: Content, destination: Path, *, progress_callback=None) -> Path:
        if progress_callback is None:
            return self.media_downloader.download(content.canonical_url, destination)
        return self.media_downloader.download(
            content.canonical_url,
            destination,
            progress_callback=progress_callback,
        )


class YouTubeSourceAdapter(YtDlpSourceAdapter):
    platform = "youtube"
    hosts = ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")

    def _discover_url(self, source: Source) -> str:
        parsed = urlparse(source.canonical_url)
        path = parsed.path.rstrip("/")
        if re.fullmatch(r"/(?:@[^/]+|(?:channel|c|user)/[^/]+)", path):
            return f"{parsed.scheme}://{parsed.netloc}{path}/videos"
        return source.canonical_url


class BilibiliSourceAdapter(YtDlpSourceAdapter):
    platform = "bilibili"
    hosts = ("bilibili.com", "www.bilibili.com", "m.bilibili.com", "b23.tv")
    bypass_proxy = True

    def _canonical_profile_url(self, url: str, external_id: str, info: dict) -> str:
        if external_id.isdigit():
            return f"https://space.bilibili.com/{external_id}"
        parsed = urlparse(url)
        if (parsed.hostname or "").lower() == "space.bilibili.com":
            uid = parsed.path.strip("/").split("/")[0]
            if uid.isdigit():
                return f"https://space.bilibili.com/{uid}"
        return super()._canonical_profile_url(url, external_id, info)
