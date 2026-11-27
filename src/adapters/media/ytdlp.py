from __future__ import annotations

from pathlib import Path
from typing import Any

import yt_dlp

from src.adapters.auth.platforms import PlatformSessionStore
from src.adapters.sources.base import SourceFetchError, SourceUnavailableError
from src.config import get_settings


class MediaDownloadError(RuntimeError):
    pass


class YtDlpMediaDownloader:
    def __init__(self, ydl_factory=None, *, platform: str = "", session_store: PlatformSessionStore | None = None):
        self.ydl_factory = ydl_factory or yt_dlp.YoutubeDL
        self.platform = platform
        self.session_store = session_store or PlatformSessionStore(get_settings().auth_dir)

    @staticmethod
    def _prepare_destination(destination: Path) -> None:
        if destination.exists() and not destination.is_dir():
            raise MediaDownloadError(f"下载目标不是目录：{destination}")
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise MediaDownloadError(f"无法创建下载目录：{destination}") from error

    @staticmethod
    def _validate_output(path: Path, destination: Path) -> Path:
        resolved_path = path.resolve()
        if not resolved_path.is_relative_to(destination.resolve()):
            raise MediaDownloadError("下载文件必须位于目标目录内")
        if not resolved_path.is_file() or resolved_path.stat().st_size == 0:
            raise MediaDownloadError("下载完成但未找到有效媒体文件")
        return path

    def download(self, url: str, destination: Path) -> Path:
        self._prepare_destination(destination)
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": False,
            "ignoreerrors": False,
            "noplaylist": True,
            "socket_timeout": 30,
            "retries": 2,
            "extractor_retries": 1,
            "format": "bestaudio/best",
            "outtmpl": str(destination / "%(id)s.%(ext)s"),
        }
        if self.platform:
            cookie_jar = self.session_store.cookie_jar(self.platform)
            if cookie_jar is not None:
                options["cookiejar"] = cookie_jar
        try:
            with self.ydl_factory(options) as ydl:
                info = ydl.extract_info(url, download=True)
                if info is None:
                    raise SourceUnavailableError("内容不可用、已删除或需要授权；可改用手动导入")
                requested = info.get("requested_downloads") or []
                if requested and requested[0].get("filepath"):
                    path = Path(requested[0]["filepath"])
                else:
                    path = Path(ydl.prepare_filename(info))
        except yt_dlp.utils.DownloadError:
            raise SourceFetchError("平台拒绝访问或下载超时；可检查公开访问、登录后重试，或改用手动导入") from None
        return self._validate_output(path, destination)
