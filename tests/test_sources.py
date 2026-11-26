from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select

from src.adapters.sources.base import DiscoveryPage, SourceProfile
from src.adapters.sources.registry import SourceRegistry
from src.adapters.sources.ytdlp import YouTubeSourceAdapter
from src.db.models import Content, Job, LibraryItem, Source, Subscription, User
from src.jobs.service import JobService
from src.services.sources import SourceService
from tests.source_fakes import FakeSourceAdapter, make_video_item


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def job_service(session_factory):
    return JobService(session_factory)


@pytest.fixture()
def principal(principal_factory):
    return principal_factory()


@pytest.fixture()
def now():
    return datetime(2026, 11, 26, 3, 0, tzinfo=UTC)


@pytest.fixture()
def adapter():
    return FakeSourceAdapter()


@pytest.fixture()
def service(session_factory, job_service, adapter):
    return SourceService(session_factory, SourceRegistry([adapter]), job_service)


def subscribed_at(service, principal, source, now):
    with service.session_factory() as session:
        subscription = Subscription(user_id=principal.user_id, source_id=source.id, subscribed_at=now)
        session.add(subscription)
        session.commit()
        return subscription.id


def test_discovery_skips_unavailable_without_blocking(service, adapter, principal, now):
    cutoff = now - timedelta(days=365)
    adapter.pages = [
        DiscoveryPage(
            items=[
                make_video_item("normal", cutoff),
                make_video_item("older", cutoff - timedelta(seconds=1)),
                make_video_item("upcoming", now, availability="upcoming"),
            ],
            next_cursor="page-2",
        ),
        DiscoveryPage(
            items=[
                make_video_item("short", now - timedelta(days=1)),
                make_video_item("replay", now - timedelta(days=2), metadata={"channel_id": "channel-1", "live_status": "was_live"}),
                make_video_item("live", now, availability="live"),
                make_video_item("private", now, availability="private"),
            ],
            next_cursor=None,
        ),
    ]
    profile = adapter.profile("https://www.youtube.com/@macro")
    with service.session_factory() as session:
        source = Source(
            platform="youtube",
            external_id=profile.external_id,
            canonical_url=profile.canonical_url,
            name=profile.name,
        )
        session.add(source)
        session.commit()
    subscription_id = subscribed_at(service, principal, source, now)

    result = service.discover_subscription(subscription_id, now)

    assert {item.external_id for item in result.processable} == {"normal", "short", "replay"}
    assert result.unavailable["upcoming"] == "upcoming"
    assert result.unavailable["live"] == "live"
    assert result.unavailable["private"] == "private"
    assert len(result.download_jobs) == 3
    assert adapter.discover_calls == 2
    with service.session_factory() as session:
        assert session.query(Job).count() == 3
        assert session.query(LibraryItem).count() == 6


def test_repeated_discovery_is_idempotent_and_library_is_per_user(service, adapter, principal, session_factory, now):
    source_profile = adapter.profile("https://www.youtube.com/@macro")
    with service.session_factory() as session:
        source = Source(
            platform="youtube",
            external_id=source_profile.external_id,
            canonical_url=source_profile.canonical_url,
            name=source_profile.name,
        )
        session.add(source)
        session.commit()
    subscription_id = subscribed_at(service, principal, source, now)
    adapter.pages = [DiscoveryPage([make_video_item("normal", now)], None)]

    first = service.discover_subscription(subscription_id, now)
    adapter.pages = [
        DiscoveryPage(
            [make_video_item("normal-alias", now, canonical_url="https://www.youtube.com/watch?v=normal")],
            None,
        )
    ]
    second = service.discover_subscription(subscription_id, now)

    assert adapter.since_values[:2] == [now - timedelta(days=365), now]
    assert first.download_jobs[0].id == second.download_jobs[0].id
    with service.session_factory() as session:
        assert session.query(Job).count() == 1
        assert session.query(LibraryItem).count() == 1
        other = User(display_name="Other")
        session.add(other)
        session.flush()
        other_subscription = Subscription(user_id=other.id, source_id=source.id, subscribed_at=now)
        session.add(other_subscription)
        session.commit()
        other_subscription_id = other_subscription.id
    adapter.pages = [DiscoveryPage([make_video_item("normal", now)], None)]
    service.discover_subscription(other_subscription_id, now)
    with service.session_factory() as session:
        assert session.query(LibraryItem).count() == 2
        assert session.query(Content).count() == 1


def test_single_video_import_does_not_trigger_channel_backfill(service, adapter, principal):
    content = service.import_video(principal, "https://www.youtube.com/watch?v=single")

    assert content.external_id == "single"
    assert adapter.profile_calls == 0
    assert adapter.discover_calls == 0
    with service.session_factory() as session:
        assert session.query(LibraryItem).count() == 1
        job = session.query(Job).one()
        assert job.kind == "download"
        assert job.content_id == content.id


def test_download_never_expands_playlist(tmp_path):
    captured_options = {}

    class FakeYDL:
        def __init__(self, options):
            captured_options.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            path = tmp_path / "single.m4a"
            path.write_bytes(b"audio")
            return {"id": "single", "requested_downloads": [{"filepath": str(path)}]}

    content = Content(
        platform="youtube",
        external_id="single",
        canonical_url="https://www.youtube.com/watch?v=single&list=channel-uploads",
    )
    result = YouTubeSourceAdapter(ydl_factory=FakeYDL).download(content, tmp_path)

    assert result == tmp_path / "single.m4a"
    assert captured_options["noplaylist"] is True


def test_ytdlp_fetches_details_when_flat_entries_lack_exact_dates():
    calls = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            calls.append((url, self.options.get("extract_flat")))
            if self.options.get("extract_flat"):
                return {"_type": "playlist", "entries": [{"_type": "url", "id": "short", "url": "https://youtube.com/shorts/short"}]}
            return {
                "_type": "video",
                "id": "short",
                "title": "Short",
                "webpage_url": "https://www.youtube.com/shorts/short",
                "timestamp": 1764000000,
                "availability": "public",
                "live_status": "not_live",
                "channel_id": "channel-1",
                "channel": "频道",
            }

    adapter = YouTubeSourceAdapter(ydl_factory=FakeYDL)
    source = Source(platform="youtube", external_id="channel-1", canonical_url="https://youtube.com/@c", name="频道")
    page = adapter.discover(source, datetime.fromtimestamp(1760000000, UTC))

    assert len(page.items) == 1
    assert page.items[0].published_at == datetime.fromtimestamp(1764000000, UTC)
    assert page.items[0].availability == "available"
    assert page.items[0].canonical_url == "https://www.youtube.com/watch?v=short"
    assert len(calls) == 2


def test_registry_recognizes_bilibili(adapter):
    bili = FakeSourceAdapter(platform="bilibili", hosts=("bilibili.com", "www.bilibili.com", "b23.tv"))
    registry = SourceRegistry([adapter, bili])

    assert registry.for_url("https://www.bilibili.com/video/BV1xx411c7XX") is bili
    assert registry.for_url("https://youtu.be/single") is adapter
