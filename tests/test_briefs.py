from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from src.db.models import DailyBrief, Job, LibraryItem, Transcript, TranscriptSegment
from src.pipeline.brief import BriefHandler
from src.schemas.briefs import BriefHighlightInput, BriefResult, BriefValidationError
from src.services.briefs import BriefService
from src.services.viewpoints import ViewpointService
from tests.viewpoint_helpers import persist_viewpoint, valid_update


class FakeBriefProvider:
    provider = "fake"
    model = "fake-brief-model"

    def __init__(self):
        self.requests = []
        self.viewpoint_id = None
        self.invalid = False

    def summarize(self, request):
        self.requests.append(request)
        viewpoint_id = uuid4() if self.invalid else self.viewpoint_id
        return BriefResult.model_construct(
            summary="当日观点概览",
            highlights=[BriefHighlightInput.model_construct(text="有来源的重点", viewpoint_id=viewpoint_id)],
        )


@pytest.fixture()
def brief_setup(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    provider = FakeBriefProvider()
    return factory, principal_factory(), provider, BriefService(factory, provider=provider)


def add_to_library(factory, principal, content, viewpoint_type="prediction"):
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        viewpoint = persist_viewpoint(session, principal, attached, viewpoint_type=viewpoint_type)
        if attached.content_type == "video":
            transcript = Transcript(content_id=attached.id, text="原文", provider="fake", model="fake")
            session.add(transcript)
            session.flush()
            session.add(TranscriptSegment(transcript_id=transcript.id, index=0, start_ms=100, end_ms=1000, text="原文"))
        session.commit()
        return viewpoint


def test_publication_day_counts_and_citations_come_from_database(
    brief_setup, principal_factory, content_factory
):
    factory, principal, provider, service = brief_setup
    old = content_factory(
        published_at=datetime(2026, 11, 24, 16, 0, tzinfo=UTC),
        imported_at=datetime(2026, 11, 26, 3, 0, tzinfo=UTC),
    )
    current = content_factory(published_at=datetime(2026, 11, 25, 16, 0, tzinfo=UTC))
    old_viewpoint = add_to_library(factory, principal, old, "interpretation")
    current_viewpoint = add_to_library(factory, principal, current, "prediction")
    provider.viewpoint_id = current_viewpoint.id

    today = service.generate(principal, date(2026, 11, 26))

    assert set(today.content_ids) == {current.id}
    assert old_viewpoint.content_id not in today.content_ids
    assert (today.content_count, today.interpretation_count, today.prediction_count) == (1, 0, 1)
    assert today.highlights[0].viewpoint_id == current_viewpoint.id
    assert today.highlights[0].content_id == current.id
    assert provider.requests[0].brief_date == date(2026, 11, 26)
    assert service.get(principal, date(2026, 11, 26)).status == "ready"


def test_local_midnight_and_estimated_dates(brief_setup, content_factory):
    factory, principal, provider, service = brief_setup
    yesterday = content_factory(published_at=datetime(2026, 11, 25, 15, 59, 59, tzinfo=UTC))
    today = content_factory(published_at=datetime(2026, 11, 25, 16, 0, 0, tzinfo=UTC))
    estimated = content_factory(
        published_at=None,
        published_at_estimated=True,
        imported_at=datetime(2026, 11, 26, 2, 0, tzinfo=UTC),
    )
    missing = content_factory(published_at=None, published_at_estimated=False)
    yesterday_viewpoint = add_to_library(factory, principal, yesterday)
    today_viewpoint = add_to_library(factory, principal, today)
    add_to_library(factory, principal, estimated)
    add_to_library(factory, principal, missing)
    provider.viewpoint_id = today_viewpoint.id

    brief = service.generate(principal, date(2026, 11, 26))

    assert set(brief.content_ids) == {today.id, estimated.id}
    provider.viewpoint_id = yesterday_viewpoint.id
    assert service.generate(principal, date(2026, 11, 25)).content_ids == [yesterday.id]


def test_empty_brief_does_not_call_llm(brief_setup):
    _, principal, provider, service = brief_setup

    brief = service.generate(principal, date(2026, 11, 26))

    assert brief.status == "ready"
    assert brief.highlights == []
    assert brief.content_count == 0
    assert provider.requests == []


@pytest.mark.parametrize("invalid", [True, False])
def test_invalid_or_uncited_model_output_is_not_saved(brief_setup, content_factory, invalid):
    factory, principal, provider, service = brief_setup
    content = content_factory()
    viewpoint = add_to_library(factory, principal, content)
    provider.invalid = invalid
    if not invalid:
        provider.viewpoint_id = None

    with pytest.raises(BriefValidationError):
        service.generate(principal, date(2026, 11, 26))

    with factory() as session:
        assert session.query(DailyBrief).count() == 0
    assert viewpoint.id is not None


def test_brief_does_not_include_other_users_viewpoints(
    brief_setup, user_factory, source_factory, content_factory
):
    factory, principal, provider, service = brief_setup
    other = user_factory()
    private_source = source_factory(visibility="private", owner_user_id=other.id, platform="local")
    private = content_factory(
        source=private_source, visibility="private", owner_user_id=other.id, platform="local"
    )
    from src.schemas.auth import Principal

    other_principal = Principal(user_id=other.id, display_name=other.display_name)
    add_to_library(factory, other_principal, private)

    assert service.generate(principal, date(2026, 11, 26)).content_ids == []
    assert provider.requests == []


def test_edit_invalidates_only_its_publication_day(brief_setup, content_factory):
    factory, principal, provider, service = brief_setup
    yesterday = content_factory(published_at=datetime(2026, 11, 25, 1, 0, tzinfo=UTC))
    today = content_factory(published_at=datetime(2026, 11, 26, 1, 0, tzinfo=UTC))
    yesterday_view = add_to_library(factory, principal, yesterday)
    today_view = add_to_library(factory, principal, today)
    provider.viewpoint_id = yesterday_view.id
    service.generate(principal, date(2026, 11, 25))
    provider.viewpoint_id = today_view.id
    service.generate(principal, date(2026, 11, 26))
    viewpoints = ViewpointService(factory)

    viewpoints.update(principal, yesterday_view.id, valid_update())

    assert service.get(principal, date(2026, 11, 25)).status == "stale"
    assert service.get(principal, date(2026, 11, 26)).status == "ready"
    assert viewpoints.get_view(principal, yesterday_view.id).statement == "修订后的观点"


def test_refresh_reuses_active_job_and_new_completed_job_gets_new_key(brief_setup):
    factory, principal, _, service = brief_setup

    first = service.request_refresh(principal, date(2026, 11, 26))
    repeated = service.request_refresh(principal, date(2026, 11, 26))
    with factory() as session:
        session.get(Job, first.id).status = "succeeded"
        session.commit()
    refreshed = service.request_refresh(principal, date(2026, 11, 26))

    assert first.id == repeated.id
    assert refreshed.id != first.id
    assert refreshed.kind == "brief"
    assert refreshed.payload == {"brief_date": "2026-11-26"}


def test_brief_handler_uses_job_user_and_date(brief_setup):
    _, principal, provider, service = brief_setup
    job = Job(user_id=principal.user_id, kind="brief", idempotency_key="brief-test", payload={"brief_date": "2026-11-26"})

    BriefHandler(service)(job)

    assert service.get(principal, date(2026, 11, 26)).status == "ready"
    assert provider.requests == []


def test_openai_brief_response_preserves_viewpoint_citation():
    import json
    from types import SimpleNamespace

    from src.adapters.llm.openai_compatible import OpenAICompatibleProvider
    from src.schemas.briefs import BriefRequest

    viewpoint_id = uuid4()
    body = {"summary": "概览", "highlights": [{"text": "重点", "viewpoint_id": str(viewpoint_id)}]}
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)))]
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: response))
    )

    result = OpenAICompatibleProvider(client, "test-model").summarize(
        BriefRequest(brief_date=date(2026, 11, 26), viewpoints=[])
    )

    assert result.summary == "概览"
    assert result.highlights[0].viewpoint_id == viewpoint_id


def test_estimated_legacy_publication_time_does_not_move_content_to_import_day(brief_setup, content_factory):
    factory, principal, provider, service = brief_setup
    legacy = content_factory(
        published_at=datetime(2025, 1, 1, 8, 0, tzinfo=UTC),
        published_at_estimated=True,
        imported_at=datetime(2026, 11, 26, 3, 0, tzinfo=UTC),
    )
    viewpoint = add_to_library(factory, principal, legacy)
    provider.viewpoint_id = viewpoint.id

    assert service.generate(principal, date(2026, 11, 26)).content_ids == []
    assert service.generate(principal, date(2025, 1, 1)).content_ids == [legacy.id]

    service.generate(principal, date(2026, 11, 26))
    ViewpointService(factory).update(principal, viewpoint.id, valid_update())
    assert service.get(principal, date(2025, 1, 1)).status == "stale"
    assert service.get(principal, date(2026, 11, 26)).status == "ready"
