from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import Job, LibraryItem
from src.schemas.auth import Principal
from src.services.content_queries import ContentQueryService
from tests.viewpoint_helpers import persist_viewpoint


@pytest.fixture()
def content_client(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        viewpoint = persist_viewpoint(session, principal, content)
        viewpoint.edited_by_user = True
        session.add(
            Job(
                user_id=principal.user_id,
                kind="analyze",
                status="failed",
                idempotency_key="failed-analysis",
                content_id=content.id,
                attempt=4,
                last_error="模拟失败",
            )
        )
        session.commit()
    service = ContentQueryService(factory)
    app = create_app(content_query_service=service)
    app.dependency_overrides[get_current_principal] = lambda: principal
    with TestClient(app) as client:
        yield client, principal, content, factory


def test_timeline_detail_read_reanalysis_and_job_routes(content_client):
    client, principal, content, factory = content_client

    timeline = client.get("/api/v1/contents")
    source_timeline = client.get(f"/api/v1/sources/{content.source_id}/timeline")
    detail = client.get(f"/api/v1/contents/{content.id}")
    read = client.post(f"/api/v1/contents/{content.id}/read")
    read_all = client.post(f"/api/v1/sources/{content.source_id}/read-all")

    assert timeline.status_code == 200
    assert timeline.json()["items"][0]["id"] == str(content.id)
    assert len(source_timeline.json()["items"]) == 1
    assert detail.json()["viewpoints"][0]["edited_by_user"] is True
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    assert read_all.json()["updated"] == 0

    rejected = client.post(f"/api/v1/contents/{content.id}/reanalyze", json={"force": False})
    accepted = client.post(f"/api/v1/contents/{content.id}/reanalyze", json={"force": True})
    assert rejected.status_code == 409
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["payload"] == {"force": True}

    failed = client.get("/api/v1/jobs", params={"status": "failed"})
    assert failed.status_code == 200
    assert failed.json()[0]["last_error"] == "模拟失败"
    job_id = failed.json()[0]["id"]
    retried = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert retried.status_code == 202
    assert retried.json()["status"] == "queued"
    assert retried.json()["attempt"] == 0


def test_content_api_does_not_expose_private_content_to_other_user(
    content_client, user_factory, source_factory, content_factory
):
    client, principal, public_content, factory = content_client
    other = user_factory("Second")
    private_source = source_factory(
        platform="local", visibility="private", owner_user_id=principal.user_id, name="私有来源"
    )
    private = content_factory(
        source=private_source,
        platform="local",
        visibility="private",
        owner_user_id=principal.user_id,
    )
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=private.id))
        session.commit()
    client.app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=other.id, display_name=other.display_name
    )

    assert client.get(f"/api/v1/contents/{private.id}").status_code == 404
    assert client.get(f"/api/v1/contents/{public_content.id}").status_code == 404
    assert client.post(f"/api/v1/contents/{private.id}/read").status_code == 404
    assert client.get("/api/v1/contents").json()["items"] == []
    assert client.get("/api/v1/jobs").json() == []


def test_job_detail_is_scoped_to_current_user(content_client, user_factory):
    client, principal, _, _ = content_client
    job_id = client.get("/api/v1/jobs").json()[0]["id"]

    detail = client.get(f"/api/v1/jobs/{job_id}")

    assert detail.status_code == 200
    assert detail.json()["id"] == job_id
    other = user_factory("Second")
    client.app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=other.id, display_name=other.display_name
    )
    assert client.get(f"/api/v1/jobs/{job_id}").status_code == 404
