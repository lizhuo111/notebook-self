from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import Job
from src.services.briefs import BriefService


class NeverCalledApiBriefProvider:
    def __init__(self):
        self.calls = 0

    def summarize(self, request):
        self.calls += 1
        raise AssertionError("Daily brief LLM must not be called")


def test_brief_endpoints_return_410_without_invoking_llm(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    provider = NeverCalledApiBriefProvider()
    service = BriefService(factory, provider=provider)
    app = create_app(brief_service=service)
    app.dependency_overrides[get_current_principal] = lambda: principal

    with TestClient(app) as client:
        get_resp = client.get("/api/v1/briefs/2026-12-01")
        post_resp = client.post("/api/v1/briefs/2026-12-01/refresh")

    assert get_resp.status_code == 410
    assert post_resp.status_code == 410
    assert "下线" in get_resp.json()["detail"]
    assert provider.calls == 0
    with factory() as session:
        assert session.query(Job).filter_by(kind="brief").count() == 0
