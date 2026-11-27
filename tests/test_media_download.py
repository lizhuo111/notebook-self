from __future__ import annotations

from unittest.mock import Mock

import pytest
import yt_dlp

from src.adapters.media import MediaDownloadError, YtDlpMediaDownloader
from src.adapters.sources.base import SourceFetchError, SourceUnavailableError
from src.adapters.sources.ytdlp import YouTubeSourceAdapter
from src.db.models import Content


def fake_ydl_factory(handler):
    calls = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            calls.append({"url": url, "download": download, "options": self.options})
            return handler(self, url)

        def prepare_filename(self, info):
            return info["filepath"]

    return FakeYDL, calls


def test_media_downloader_is_independently_usable(tmp_path):
    destination = tmp_path / "nested" / "audio"
    path = destination / "single.m4a"

    def download(ydl, url):
        path.write_bytes(b"audio")
        return {"id": "single", "requested_downloads": [{"filepath": str(path)}]}

    factory, calls = fake_ydl_factory(download)
    from src.adapters.auth.platforms import PlatformSessionStore

    store = PlatformSessionStore(tmp_path / "empty-auth")
    result = YtDlpMediaDownloader(
        ydl_factory=factory,
        platform="youtube",
        session_store=store,
    ).download("https://youtu.be/single", destination)

    assert result == path
    assert result.read_bytes() == b"audio"
    assert len(calls) == 1
    assert calls[0]["url"] == "https://youtu.be/single"
    assert calls[0]["download"] is True
    assert calls[0]["options"] == {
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


def test_media_downloader_falls_back_to_ytdlp_prepared_filename(tmp_path):
    path = tmp_path / "prepared.m4a"

    def download(ydl, url):
        path.write_bytes(b"audio")
        return {"id": "single", "filepath": str(path)}

    factory, calls = fake_ydl_factory(download)
    result = YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", tmp_path)

    assert result == path


def test_source_adapter_delegates_download_to_composed_downloader(tmp_path):
    path = tmp_path / "single.m4a"
    downloader = Mock(spec=YtDlpMediaDownloader)
    downloader.download.return_value = path
    adapter = YouTubeSourceAdapter(media_downloader=downloader)
    content = Content(
        platform="youtube",
        external_id="single",
        canonical_url="https://www.youtube.com/watch?v=single&list=uploads",
    )

    result = adapter.download(content, tmp_path)

    assert result is path
    downloader.download.assert_called_once_with(content.canonical_url, tmp_path)


def test_source_adapter_shares_its_factory_with_the_default_downloader():
    factory = object()
    adapter = YouTubeSourceAdapter(ydl_factory=factory)

    assert adapter.media_downloader.ydl_factory is factory
    assert adapter.media_downloader.platform == "youtube"
    assert adapter.media_downloader.session_store is adapter.session_store


@pytest.mark.parametrize("file_content", [None, b""])
def test_media_downloader_rejects_missing_or_empty_output(tmp_path, file_content):
    path = tmp_path / "single.m4a"

    def download(ydl, url):
        if file_content is not None:
            path.write_bytes(file_content)
        return {"id": "single", "requested_downloads": [{"filepath": str(path)}]}

    factory, calls = fake_ydl_factory(download)
    with pytest.raises(MediaDownloadError, match="有效媒体文件"):
        YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", tmp_path)


def test_media_downloader_rejects_output_outside_destination(tmp_path):
    destination = tmp_path / "audio"
    outside = tmp_path / "outside.m4a"

    def download(ydl, url):
        outside.write_bytes(b"audio")
        return {"id": "single", "requested_downloads": [{"filepath": str(outside)}]}

    factory, calls = fake_ydl_factory(download)
    with pytest.raises(MediaDownloadError, match="目标目录内"):
        YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", destination)


def test_media_downloader_rejects_a_file_as_destination_before_download(tmp_path):
    destination = tmp_path / "not-a-directory"
    destination.write_bytes(b"file")
    factory, calls = fake_ydl_factory(lambda ydl, url: pytest.fail("不应发起下载"))

    with pytest.raises(MediaDownloadError, match="不是目录"):
        YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", destination)
    assert calls == []


def test_media_downloader_sanitizes_platform_errors(tmp_path):
    def download(ydl, url):
        raise yt_dlp.utils.DownloadError("api_key=fake-sensitive-value")

    factory, calls = fake_ydl_factory(download)
    with pytest.raises(SourceFetchError) as captured:
        YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", tmp_path)

    assert "手动导入" in str(captured.value)
    assert "fake-sensitive-value" not in str(captured.value)


def test_media_downloader_rejects_unavailable_content(tmp_path):
    factory, calls = fake_ydl_factory(lambda ydl, url: None)

    with pytest.raises(SourceUnavailableError, match="手动导入"):
        YtDlpMediaDownloader(ydl_factory=factory).download("https://youtu.be/single", tmp_path)
