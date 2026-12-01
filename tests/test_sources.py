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


def test_discovery_keeps_selected_lookback_across_syncs(service, adapter, principal, now, monkeypatch):
    monkeypatch.setattr("src.services.sources.subscriptions.utcnow", lambda: now)
    subscription, _ = service.subscribe_with_job(
        principal, "https://www.youtube.com/@macro", lookback_days=7,
    )
    adapter.pages = [
        DiscoveryPage([
            make_video_item("older", now - timedelta(days=8)),
            make_video_item("recent", now - timedelta(days=2)),
        ], None),
    ]

    result = service.discover_subscription(subscription.id, now)

    assert [item.external_id for item in result.processable] == ["recent"]
    assert adapter.since_values == [subscription.subscribed_at - timedelta(days=7)]
    with service.session_factory() as session:
        state = session.get(Subscription, subscription.id).sync_cursor
        assert state == {
            "next_cursor": None,
            "last_published_at": (now - timedelta(days=2)).isoformat(),
            "lookback_days": 7,
        }

    adapter.pages = [DiscoveryPage([], None)]
    service.discover_subscription(subscription.id, now + timedelta(hours=1))

    with service.session_factory() as session:
        assert session.get(Subscription, subscription.id).sync_cursor["lookback_days"] == 7


@pytest.mark.parametrize("lookback_days", [1, 366, "7"])
def test_subscribe_rejects_unsupported_lookback(service, principal, adapter, lookback_days):
    with pytest.raises(ValueError, match="回溯范围"):
        service.subscribe_with_job(
            principal, "https://www.youtube.com/@macro", lookback_days=lookback_days,
        )
    assert adapter.profile_calls == 0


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


def test_metadata_requests_use_bounded_timeouts_and_no_retries():
    options = {}

    class FakeYDL:
        def __init__(self, values):
            options.update(values)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            return {"_type": "video", "id": "single", "title": "标题"}

    item = YouTubeSourceAdapter(ydl_factory=FakeYDL).video("https://youtu.be/single")

    profile = YouTubeSourceAdapter(ydl_factory=FakeYDL).profile("https://youtube.com/@example")

    assert item.external_id == "single"
    assert profile.external_id == "single"
    assert options["playlistend"] == 1
    assert options["socket_timeout"] == 20
    assert options["retries"] == 0
    assert options["extractor_retries"] == 0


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


def test_discovery_does_not_hide_programming_errors_as_unavailable(monkeypatch):
    adapter = YouTubeSourceAdapter()
    monkeypatch.setattr(adapter, "_extract", lambda url, flat=False: {
        "_type": "playlist",
        "entries": [{"_type": "video", "id": "broken", "url": "https://youtu.be/broken"}],
    })
    monkeypatch.setattr(adapter, "_to_item", lambda info: (_ for _ in ()).throw(ValueError("programming bug")))
    source = Source(platform="youtube", external_id="channel-1", canonical_url="https://youtube.com/@c", name="频道")

    with pytest.raises(ValueError, match="programming bug"):
        adapter.discover(source, datetime.now(UTC))


def test_registry_recognizes_bilibili(adapter):
    bili = FakeSourceAdapter(platform="bilibili", hosts=("bilibili.com", "www.bilibili.com", "b23.tv"))
    registry = SourceRegistry([adapter, bili])

    assert registry.for_url("https://www.bilibili.com/video/BV1xx411c7XX") is bili
    assert registry.for_url("https://youtu.be/single") is adapter


def test_bilibili_video_with_formats_and_missing_flags_is_processable(session_factory, job_service, principal):
    from src.adapters.sources.ytdlp import BilibiliSourceAdapter

    adapter = BilibiliSourceAdapter()
    raw_metadata = {
        "_type": "video",
        "id": "BV1xx411c7XX",
        "title": "普通财经视频",
        "webpage_url": "https://www.bilibili.com/video/BV1xx411c7XX",
        "timestamp": 1764000000,
        "duration": 123.5,
        "channel_id": "channel-1",
        "channel": "财经观察",
        "formats": [{"format_id": "30032", "ext": "mp4", "url": "https://cdn.example/video.m4s"}],
    }
    item = adapter._to_item(raw_metadata)
    assert item.availability == "available"

    adapter.video = lambda url: item
    service = SourceService(session_factory, SourceRegistry([adapter]), job_service)
    content = service.import_video(principal, raw_metadata["webpage_url"])

    assert content.availability == "available"
    with session_factory() as session:
        assert session.scalar(select(Job).where(Job.content_id == content.id, Job.kind == "download")) is not None


def test_bilibili_video_without_formats_does_not_fabricate_download():
    from src.adapters.sources.ytdlp import BilibiliSourceAdapter

    item = BilibiliSourceAdapter()._to_item({
        "_type": "video", "id": "BV-no-media", "title": "不可下载", "timestamp": 1764000000,
    })

    assert item.availability == "unknown"


def test_future_upcoming_entry_does_not_hide_later_normal_uploads(service, adapter, principal, now):
    profile = adapter.profile("https://www.youtube.com/@macro")
    with service.session_factory() as session:
        source = Source(platform="youtube", external_id=profile.external_id, canonical_url=profile.canonical_url, name=profile.name)
        session.add(source)
        session.commit()
    subscription_id = subscribed_at(service, principal, source, now)
    normal_time = now - timedelta(days=1)
    adapter.pages = [DiscoveryPage([
        make_video_item("future", now + timedelta(days=30), availability="upcoming"),
        make_video_item("normal", normal_time),
    ], None)]

    service.discover_subscription(subscription_id, now)
    adapter.pages = [DiscoveryPage([make_video_item("new-normal", now)], None)]
    result = service.discover_subscription(subscription_id, now + timedelta(hours=1))

    assert [item.external_id for item in result.processable] == ["new-normal"]
    assert adapter.since_values[-1] == normal_time


def test_temporary_detail_failure_preserves_reliable_content_metadata(service, adapter, principal, now):
    profile = adapter.profile("https://www.youtube.com/@macro")
    with service.session_factory() as session:
        source = Source(platform="youtube", external_id=profile.external_id, canonical_url=profile.canonical_url, name=profile.name)
        session.add(source)
        session.commit()
    subscription_id = subscribed_at(service, principal, source, now)
    adapter.pages = [DiscoveryPage([make_video_item("normal", now, duration_ms=120000)], None)]
    service.discover_subscription(subscription_id, now)
    adapter.pages = [DiscoveryPage([make_video_item(
        "normal", None, title="normal", availability="unavailable", duration_ms=None,
        metadata={"channel_id": "channel-1", "detail_error": True},
    )], None)]

    service.discover_subscription(subscription_id, now)

    with service.session_factory() as session:
        content = session.scalar(select(Content).where(Content.external_id == "normal"))
        assert content.title == "视频 normal"
        assert content.published_at == now
        assert content.published_at_estimated is False
        assert content.duration_ms == 120000
        assert content.availability == "available"


def test_ytdlp_platform_failures_are_actionable_and_sanitized(tmp_path):
    import yt_dlp

    from src.adapters.sources.base import SourceFetchError, SourceUnavailableError

    class FailingYDL:
        def __init__(self, options):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            raise yt_dlp.utils.DownloadError("api_key=fake-sensitive-value")

    with pytest.raises(SourceFetchError) as captured:
        YouTubeSourceAdapter(ydl_factory=FailingYDL).video("https://youtu.be/single")
    assert "手动导入" in str(captured.value)
    assert "fake-sensitive-value" not in str(captured.value)

    class EmptyYDL(FailingYDL):
        def extract_info(self, url, download):
            return None

    with pytest.raises(SourceUnavailableError, match="手动导入"):
        YouTubeSourceAdapter(ydl_factory=EmptyYDL).video("https://youtu.be/single")


def test_ytdlp_discover_stops_early_after_consecutive_entries_older_than_since():
    since = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    detail_calls = []

    def entry_generator():
        yield {"_type": "url", "id": "recent-1", "url": "https://youtu.be/recent-1"}
        for index in range(10):
            yield {"_type": "url", "id": f"old-{index}", "url": f"https://youtu.be/old-{index}"}

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            if self.options.get("extract_flat"):
                return {"_type": "playlist", "entries": entry_generator()}
            detail_calls.append(url)
            video_id = url.rsplit("/", 1)[-1]
            published = since + timedelta(hours=1) if video_id == "recent-1" else since - timedelta(days=1)
            return {
                "_type": "video",
                "id": video_id,
                "title": video_id,
                "webpage_url": f"https://www.youtube.com/watch?v={video_id}",
                "timestamp": published.timestamp(),
                "availability": "public",
                "live_status": "not_live",
                "channel_id": "channel-1",
                "channel": "频道",
            }

    adapter = YouTubeSourceAdapter(ydl_factory=FakeYDL)
    source = Source(platform="youtube", external_id="channel-1", canonical_url="https://youtube.com/@c", name="频道")
    page = adapter.discover(source, since)

    assert [item.external_id for item in page.items] == ["recent-1"]
    assert detail_calls == [
        "https://youtu.be/recent-1",
        "https://youtu.be/old-0",
        "https://youtu.be/old-1",
        "https://youtu.be/old-2",
    ]


def test_ytdlp_discover_skips_detail_fetches_for_flat_entries_older_than_since():
    since = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    detail_calls = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            if self.options.get("extract_flat"):
                return {
                    "_type": "playlist",
                    "entries": [
                        {"_type": "url", "id": "recent-1", "url": "https://youtu.be/recent-1", "timestamp": (since + timedelta(hours=2)).timestamp()},
                        {"_type": "url", "id": "old-ts", "url": "https://youtu.be/old-ts", "timestamp": (since - timedelta(hours=1)).timestamp()},
                        {"_type": "url", "id": "old-date", "url": "https://youtu.be/old-date", "upload_date": "20261110"},
                        {"_type": "url", "id": "old-ts-2", "url": "https://youtu.be/old-ts-2", "timestamp": (since - timedelta(days=5)).timestamp()},
                        {"_type": "url", "id": "never-visited", "url": "https://youtu.be/never-visited"},
                    ],
                }
            detail_calls.append(url)
            return {
                "_type": "video",
                "id": "recent-1",
                "title": "recent-1",
                "webpage_url": "https://www.youtube.com/watch?v=recent-1",
                "timestamp": (since + timedelta(hours=2)).timestamp(),
                "availability": "public",
                "live_status": "not_live",
                "channel_id": "channel-1",
                "channel": "频道",
            }

    adapter = YouTubeSourceAdapter(ydl_factory=FakeYDL)
    source = Source(platform="youtube", external_id="channel-1", canonical_url="https://youtube.com/@c", name="频道")
    page = adapter.discover(source, since)

    assert [item.external_id for item in page.items] == ["recent-1"]
    assert detail_calls == ["https://youtu.be/recent-1"]


def test_ytdlp_discover_tolerates_pinned_old_videos_before_recent_uploads():
    since = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            if self.options.get("extract_flat"):
                return {
                    "_type": "playlist",
                    "entries": [
                        {"_type": "url", "id": "pinned-1", "url": "https://youtu.be/pinned-1", "timestamp": (since - timedelta(days=90)).timestamp()},
                        {"_type": "url", "id": "pinned-2", "url": "https://youtu.be/pinned-2", "timestamp": (since - timedelta(days=60)).timestamp()},
                        {"_type": "url", "id": "recent-1", "url": "https://youtu.be/recent-1", "timestamp": (since + timedelta(hours=3)).timestamp()},
                        {"_type": "url", "id": "old-1", "url": "https://youtu.be/old-1", "timestamp": (since - timedelta(days=1)).timestamp()},
                        {"_type": "url", "id": "old-2", "url": "https://youtu.be/old-2", "timestamp": (since - timedelta(days=2)).timestamp()},
                        {"_type": "url", "id": "old-3", "url": "https://youtu.be/old-3", "timestamp": (since - timedelta(days=3)).timestamp()},
                    ],
                }
            return {
                "_type": "video",
                "id": "recent-1",
                "title": "recent-1",
                "webpage_url": "https://www.youtube.com/watch?v=recent-1",
                "timestamp": (since + timedelta(hours=3)).timestamp(),
                "availability": "public",
                "live_status": "not_live",
                "channel_id": "channel-1",
                "channel": "频道",
            }

    adapter = YouTubeSourceAdapter(ydl_factory=FakeYDL)
    source = Source(platform="youtube", external_id="channel-1", canonical_url="https://youtube.com/@c", name="频道")
    page = adapter.discover(source, since)

    assert [item.external_id for item in page.items] == ["recent-1"]


def test_resubscribe_reenables_expands_lookback_and_enqueues_new_discovery(service, adapter, principal, now):
    subscription, initial_job = service.subscribe_with_job(
        principal, "https://www.youtube.com/@macro", lookback_days=7,
    )
    adapter.pages = [DiscoveryPage([make_video_item("recent", now - timedelta(days=1))], None)]
    service.discover_subscription(subscription.id, now)
    with service.session_factory() as session:
        job = session.get(Job, initial_job.id)
        job.status = "succeeded"
        sub = session.get(Subscription, subscription.id)
        sub.enabled = False
        session.commit()

    resub, second_job = service.subscribe_with_job(
        principal, "https://www.youtube.com/@macro", lookback_days=365,
    )
    assert second_job.id != initial_job.id
    with service.session_factory() as session:
        sub = session.get(Subscription, resub.id)
        assert sub.enabled is True
        assert sub.sync_cursor["lookback_days"] == 365
        assert sub.sync_cursor["last_published_at"] is None
        session.get(Job, second_job.id).status = "succeeded"
        session.commit()

    _, third_job = service.subscribe_with_job(
        principal, "https://www.youtube.com/@macro", lookback_days=365,
    )
    assert third_job.id != second_job.id


def test_successful_sync_clears_stale_historical_failed_job_error(service, adapter, principal, now):
    subscription, _ = service.subscribe_with_job(principal, "https://www.youtube.com/@macro")
    with service.session_factory() as session:
        old_failed = Job(
            user_id=principal.user_id,
            kind="discover",
            status="failed",
            idempotency_key="old-failed-discover",
            subscription_id=subscription.id,
            last_error="昨日网络超时",
            created_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=2),
        )
        session.add(old_failed)
        session.commit()

    before = service.list_sources(principal)
    assert before[0].last_error == "昨日网络超时"

    adapter.pages = [DiscoveryPage([], None)]
    service.discover_subscription(subscription.id, now)

    after = service.list_sources(principal)
    assert after[0].last_error is None


def test_reimporting_video_with_different_asr_provider_enqueues_new_download(service, adapter, principal):
    first = service.import_video(principal, "https://www.youtube.com/watch?v=single", asr_provider="local")
    with service.session_factory() as session:
        first_job = session.scalar(select(Job).where(Job.content_id == first.id, Job.kind == "download"))
        first_job.status = "succeeded"
        session.commit()

    service.import_video(principal, "https://www.youtube.com/watch?v=single", asr_provider="openai")

    with service.session_factory() as session:
        jobs = session.scalars(select(Job).where(Job.content_id == first.id, Job.kind == "download").order_by(Job.created_at)).all()
        assert len(jobs) == 2
        assert jobs[0].payload == {"asr_provider": "local"}
        assert jobs[1].payload == {"asr_provider": "openai"}
        assert jobs[1].status == "queued"


def test_live_entry_keeps_cursor_from_skipping_it_after_newer_video_succeeds(service, adapter, principal, now):
    subscription, _ = service.subscribe_with_job(principal, "https://www.youtube.com/@macro", lookback_days=7)
    live_time = now - timedelta(hours=4)
    newer_time = now - timedelta(hours=1)
    adapter.pages = [
        DiscoveryPage([
            make_video_item("newer-vod", newer_time),
            make_video_item("live-stream", live_time, availability="live"),
        ], None)
    ]

    first = service.discover_subscription(subscription.id, now)
    assert [item.external_id for item in first.processable] == ["newer-vod"]
    assert first.unavailable["live-stream"] == "live"

    adapter.pages = [
        DiscoveryPage([
            make_video_item("live-stream", live_time, availability="available"),
        ], None)
    ]
    second = service.discover_subscription(subscription.id, now + timedelta(hours=1))
    assert [item.external_id for item in second.processable] == ["live-stream"]


def test_bilibili_adapter_bypasses_system_proxy_and_surfaces_412_block():
    import yt_dlp

    from src.adapters.sources.base import SourceFetchError
    from src.adapters.sources.ytdlp import BilibiliSourceAdapter

    captured_options = {}

    class BlockedYDL:
        def __init__(self, options):
            captured_options.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            raise yt_dlp.utils.DownloadError("ERROR: [BilibiliSpaceVideo] Request is blocked by server (412)")

    adapter = BilibiliSourceAdapter(ydl_factory=BlockedYDL)
    with pytest.raises(SourceFetchError, match="412.*扫码"):
        adapter.profile("https://space.bilibili.com/6203766")

    assert captured_options["proxy"] == ""
    assert captured_options["ignoreerrors"] is False


def test_bilibili_profile_strips_tracking_params_and_resolves_uploader_name():
    from src.adapters.sources.ytdlp import BilibiliSourceAdapter

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            if self.options.get("extract_flat"):
                return {
                    "id": "3546730274491161",
                    "title": None,
                    "channel": None,
                    "uploader": None,
                    "webpage_url": url,
                    "entries": [{"id": "BV1AkyHzFEhU", "url": "https://www.bilibili.com/video/BV1AkyHzFEhU"}],
                }
            return {"id": "BV1AkyHzFEhU", "uploader": "真实UP主", "channel": "真实UP主"}

    profile = BilibiliSourceAdapter(ydl_factory=FakeYDL).profile(
        "https://space.bilibili.com/3546730274491161?spm_id_from=333.1007.tianma.1-3-3.click"
    )

    assert profile.external_id == "3546730274491161"
    assert profile.name == "真实UP主"
    assert profile.canonical_url == "https://space.bilibili.com/3546730274491161"


def test_ytdlp_discover_paginates_with_playlist_slice_and_targets_youtube_videos_tab():
    since = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    seen = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def extract_info(self, url, download):
            if self.options.get("extract_flat"):
                seen.append((url, self.options.get("playliststart"), self.options.get("playlistend")))
                return {
                    "_type": "playlist",
                    "entries": [
                        {"_type": "playlist", "id": "shorts-tab", "title": "TED - Shorts"},
                        {
                            "_type": "video",
                            "id": "v1",
                            "title": "v1",
                            "webpage_url": "https://www.youtube.com/watch?v=v1",
                            "timestamp": (since + timedelta(hours=1)).timestamp(),
                            "availability": "public",
                            "live_status": "not_live",
                        },
                    ],
                }
            raise AssertionError("Should not need detail fetch")

    adapter = YouTubeSourceAdapter(ydl_factory=FakeYDL, discover_page_size=2)
    source = Source(
        platform="youtube",
        external_id="UCAuUUnT6oDeKwE6v1NGQxug",
        canonical_url="https://www.youtube.com/channel/UCAuUUnT6oDeKwE6v1NGQxug",
        name="TED",
    )
    page = adapter.discover(source, since)

    assert seen == [("https://www.youtube.com/channel/UCAuUUnT6oDeKwE6v1NGQxug/videos", 1, 2)]
    assert [item.external_id for item in page.items] == ["v1"]
    assert page.next_cursor == "2"




