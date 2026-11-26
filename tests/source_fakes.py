from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.adapters.sources.base import DiscoveryItem, DiscoveryPage, SourceProfile


def make_video_item(external_id: str, published_at: datetime | None, **overrides):
    values = {
        "external_id": external_id,
        "canonical_url": f"https://www.youtube.com/watch?v={external_id}",
        "title": f"视频 {external_id}",
        "published_at": published_at,
        "content_type": "video",
        "availability": "available",
        "metadata": {
            "channel_id": "channel-1",
            "channel": "宏观观察站",
            "channel_url": "https://www.youtube.com/@macro",
        },
    }
    values.update(overrides)
    return DiscoveryItem(**values)


class FakeSourceAdapter:
    def __init__(self, platform="youtube", hosts=("youtube.com", "www.youtube.com", "youtu.be")):
        self.platform = platform
        self.hosts = hosts
        self.pages = []
        self.video_item = make_video_item("single", datetime(2026, 11, 25, tzinfo=UTC))
        self.profile_calls = 0
        self.discover_calls = 0
        self.since_values = []

    def profile(self, url):
        self.profile_calls += 1
        return SourceProfile(
            platform=self.platform,
            external_id="channel-1",
            name="宏观观察站",
            canonical_url="https://www.youtube.com/@macro",
        )

    def discover(self, source, since, cursor=None):
        self.discover_calls += 1
        self.since_values.append(since)
        if self.pages:
            return self.pages.pop(0)
        return DiscoveryPage(items=[], next_cursor=None)

    def video(self, url):
        return self.video_item

    def download(self, content, destination: Path):
        path = destination / f"{content.external_id}.m4a"
        path.write_bytes(b"fake-audio")
        return path
