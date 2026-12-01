from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from src.core.errors import FeatureDisabledError
from src.db.models import Job, Source, Subscription
from src.jobs.scheduler import Scheduler
from src.jobs.service import JobService
from src.pipeline.brief import BriefHandler
from src.services.briefs import BriefService


class NeverCalledBriefProvider:
    provider = "fake"
    model = "fake-brief-model"

    def __init__(self):
        self.calls = 0

    def summarize(self, request):
        self.calls += 1
        raise AssertionError("Daily brief LLM provider must never be called after decommissioning")


def test_brief_service_generate_raises_disabled_without_calling_provider(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    provider = NeverCalledBriefProvider()
    service = BriefService(factory, provider=provider)

    with pytest.raises(FeatureDisabledError):
        service.get(principal, date(2026, 12, 1))
    with pytest.raises(FeatureDisabledError):
        service.request_refresh(principal, date(2026, 12, 1))
    with pytest.raises(FeatureDisabledError):
        service.generate(principal, date(2026, 12, 1))

    assert provider.calls == 0
    with factory() as session:
        assert session.query(Job).filter_by(kind="brief").count() == 0


def test_brief_handler_cancels_stray_job_without_calling_llm(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    provider = NeverCalledBriefProvider()
    service = BriefService(factory, provider=provider)
    jobs = JobService(factory)
    stray = jobs.enqueue(
        principal,
        "brief",
        f"brief:{principal.user_id}:2026-12-01",
        payload={"brief_date": "2026-12-01"},
        run_after=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
    )

    BriefHandler(service)(stray)

    assert provider.calls == 0


def test_scheduler_does_not_enqueue_brief_jobs(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    with factory() as session:
        source = Source(platform="youtube", external_id="ch-nobrief", canonical_url="https://video.test/ch", name="频道")
        session.add(source)
        session.flush()
        session.add(Subscription(user_id=principal.user_id, source_id=source.id, enabled=True))
        session.commit()

    scheduler = Scheduler(factory, job_service=JobService(factory))
    due = scheduler.enqueue_due(datetime(2026, 12, 1, 0, 0, tzinfo=UTC))

    assert [job.kind for job in due] == ["discover"]
    with factory() as session:
        assert session.query(Job).filter_by(kind="brief").count() == 0
