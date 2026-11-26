from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.adapters.sources.registry import SourceRegistry
from src.api.app import create_app
from src.api.deps import get_current_principal
from src.jobs.service import JobService
from src.services.sources import SourceService
from tests.source_fakes import FakeSourceAdapter


@pytest.fixture()
def client(engine, principal_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    adapter = FakeSourceAdapter()
    service = SourceService(factory, SourceRegistry([adapter]), JobService(factory))
    app = create_app(source_service=service)
    principal = principal_factory()
    app.dependency_overrides[get_current_principal] = lambda: principal
    with TestClient(app) as test_client:
        test_client.adapter = adapter
        yield test_client


def test_subscription_and_manual_sync_api(client):
    created = client.post("/api/v1/sources", json={"url": "https://www.youtube.com/@macro", "group_name": "宏观"})
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["source_id"]
    assert payload["discovery_job_id"]

    listed = client.get("/api/v1/sources")
    assert listed.status_code == 200
    assert listed.json()[0]["name"] == "宏观观察站"
    assert listed.json()[0]["group_name"] == "宏观"
    assert listed.json()[0]["unread_count"] == 0

    subscription_id = payload["subscription_id"]
    updated = client.patch(f"/api/v1/subscriptions/{subscription_id}", json={"alias": "宏观一", "enabled": False})
    assert updated.status_code == 200
    assert updated.json()["alias"] == "宏观一"
    assert updated.json()["enabled"] is False

    synced = client.post(f"/api/v1/subscriptions/{subscription_id}/sync", json={"request_id": "manual-1"})
    assert synced.status_code == 202
    assert synced.json()["kind"] == "discover"


def test_single_video_import_api(client):
    response = client.post("/api/v1/imports/video", json={"url": "https://youtu.be/single"})

    assert response.status_code == 201, response.text
    assert response.json()["external_id"] == "single"
    assert client.adapter.discover_calls == 0


def test_invalid_source_url_returns_400(client):
    response = client.post("/api/v1/sources", json={"url": "https://example.com/not-supported"})

    assert response.status_code == 400
    assert "不支持" in response.json()["detail"]
