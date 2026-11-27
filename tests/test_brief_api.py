from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import LibraryItem
from src.schemas.briefs import BriefResult
from src.services.briefs import BriefService
from tests.viewpoint_helpers import persist_viewpoint


class ApiBriefProvider:
    def __init__(self):
        self.calls = 0
        self.viewpoint_id = None

    def summarize(self, request):
        self.calls += 1
        return BriefResult(summary="简报", highlights=[{"text": "重点", "viewpoint_id": self.viewpoint_id}])


@pytest.fixture()
def brief_client(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        viewpoint = persist_viewpoint(session, principal, content)
        session.commit()
    provider = ApiBriefProvider()
    provider.viewpoint_id = viewpoint.id
    service = BriefService(factory, provider=provider)
    app = create_app(brief_service=service)
    app.dependency_overrides[get_current_principal] = lambda: principal
    with TestClient(app) as client:
        yield client, principal, service, provider


def test_get_missing_does_not_call_llm_and_refresh_enqueues_job(brief_client):
    client, principal, service, provider = brief_client

    missing = client.get("/api/v1/briefs/2026-11-26")
    refreshed = client.post("/api/v1/briefs/2026-11-26/refresh")

    assert missing.status_code == 200
    assert missing.json()["status"] == "missing"
    assert missing.json()["brief_date"] == "2026-11-26"
    assert missing.json()["content_count"] == 1
    assert missing.json()["prediction_count"] == 1
    assert missing.json()["timezone"] == "Asia/Shanghai"
    assert provider.calls == 0
    assert refreshed.status_code == 202, refreshed.text
    assert refreshed.json()["kind"] == "brief"
    assert refreshed.json()["payload"] == {"brief_date": "2026-11-26"}


def test_get_returns_ready_and_stale_without_regenerating(brief_client):
    client, principal, service, provider = brief_client

    service.generate(principal, date(2026, 11, 26))
    ready = client.get("/api/v1/briefs/2026-11-26")
    with service.session_factory() as session:
        from src.db.models import DailyBrief

        brief = session.query(DailyBrief).one()
        brief.is_stale = True
        session.commit()
    stale = client.get("/api/v1/briefs/2026-11-26")

    assert ready.json()["status"] == "ready"
    assert ready.json()["highlights"][0]["content_id"] is not None
    content_id = ready.json()["highlights"][0]["content_id"]
    assert ready.json()["source_names"][content_id] == "宏观观察站"
    assert stale.json()["status"] == "stale"
    assert stale.json()["is_stale"] is True
    assert provider.calls == 1
