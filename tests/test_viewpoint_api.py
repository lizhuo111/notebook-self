from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import LibraryItem, Transcript, TranscriptSegment, Viewpoint
from src.schemas.auth import Principal
from src.services.viewpoints import ViewpointService
from tests.viewpoint_helpers import persist_viewpoint, valid_update


@pytest.fixture()
def viewpoint_client(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    with factory() as session:
        session.add(LibraryItem(user_id=principal.user_id, content_id=content.id))
        transcript = Transcript(content_id=content.id, text="原始转写", provider="fake", model="fake")
        session.add(transcript)
        session.flush()
        session.add(TranscriptSegment(transcript_id=transcript.id, index=0, start_ms=100, end_ms=1000, text="原文"))
        viewpoint = persist_viewpoint(session, principal, content)
        session.commit()
        viewpoint_id = viewpoint.id
    app = create_app(viewpoint_service=ViewpointService(factory))
    app.dependency_overrides[get_current_principal] = lambda: principal
    with TestClient(app) as client:
        yield client, viewpoint_id, factory, principal


def test_viewpoint_patch_and_comparison_endpoints(viewpoint_client):
    client, viewpoint_id, factory, principal = viewpoint_client

    response = client.patch(
        f"/api/v1/viewpoints/{viewpoint_id}",
        json=valid_update().model_dump(),
    )
    comparison = client.get(f"/api/v1/viewpoints/{viewpoint_id}/comparison")

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(viewpoint_id)
    assert response.json()["edited_by_user"] is True
    assert response.json()["statement"] == "修订后的观点"
    assert response.json()["evidence"][0]["start_ms"] == 100
    assert comparison.status_code == 200
    assert comparison.json() is None
    with factory() as session:
        assert session.query(Viewpoint).count() == 1


def test_viewpoint_routes_return_404_for_another_user(viewpoint_client, user_factory):
    client, viewpoint_id, factory, principal = viewpoint_client
    other = user_factory("Other")
    client.app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=other.id, display_name=other.display_name
    )

    updated = client.patch(f"/api/v1/viewpoints/{viewpoint_id}", json=valid_update().model_dump())
    comparison = client.get(f"/api/v1/viewpoints/{viewpoint_id}/comparison")

    assert updated.status_code == 404
    assert comparison.status_code == 404


def test_viewpoint_patch_rejects_whitespace_only_evidence(viewpoint_client):
    client, viewpoint_id, factory, _ = viewpoint_client
    payload = valid_update().model_dump()
    payload["evidence"][0]["quote"] = " \n\t "

    response = client.patch(f"/api/v1/viewpoints/{viewpoint_id}", json=payload)

    assert response.status_code == 422
    with factory() as session:
        assert session.get(Viewpoint, viewpoint_id).statement == "当前研判"


def test_topics_and_viewpoints_feed_endpoints_respect_filters_and_user_isolation(viewpoint_client, user_factory):
    client, viewpoint_id, _, _ = viewpoint_client

    topics = client.get("/api/v1/topics")
    assert topics.status_code == 200, topics.text
    topic_rows = topics.json()
    assert len(topic_rows) == 1
    assert topic_rows[0]["topic_label"] == "财政 政策"
    assert topic_rows[0]["viewpoint_count"] == 1
    assert topic_rows[0]["prediction_count"] == 1
    assert topic_rows[0]["source_count"] == 1

    filtered = client.get("/api/v1/viewpoints", params={"topic_key": "财政 政策", "type": "prediction"})
    assert filtered.status_code == 200
    items = filtered.json()
    assert len(items) == 1
    assert items[0]["id"] == str(viewpoint_id)
    assert items[0]["source_name"] == "宏观观察站"
    assert items[0]["evidence"][0]["quote"] == "原文"

    empty_type = client.get("/api/v1/viewpoints", params={"type": "interpretation"})
    assert empty_type.status_code == 200
    assert empty_type.json() == []

    other = user_factory("Other")
    client.app.dependency_overrides[get_current_principal] = lambda: Principal(
        user_id=other.id, display_name=other.display_name
    )
    assert client.get("/api/v1/topics").json() == []
    assert client.get("/api/v1/viewpoints").json() == []

