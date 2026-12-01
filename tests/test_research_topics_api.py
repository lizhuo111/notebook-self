from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.api.app import create_app
from src.api.deps import get_current_principal
from src.db.models import Analysis, LibraryItem, ViewpointTopic
from src.services.research_topics import ResearchTopicService
from src.services.viewpoints import ViewpointService
from tests.viewpoint_helpers import persist_viewpoint


def _make_client(engine, principal):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    topic_service = ResearchTopicService(factory)
    viewpoint_service = ViewpointService(factory)
    app = create_app(viewpoint_service=viewpoint_service)
    app.state.research_topic_service = topic_service
    app.dependency_overrides[get_current_principal] = lambda: principal
    return factory, app


def _seed(factory, principal, content, *, title_label="测试观点", core_takeaway=None):
    with factory() as session:
        attached = session.merge(content)
        session.add(LibraryItem(user_id=principal.user_id, content_id=attached.id))
        analysis = Analysis(
            user_id=principal.user_id,
            content_id=attached.id,
            summary="摘要",
            core_takeaway=core_takeaway,
            provider="fake",
            model="fake",
            prompt_version="v2",
            schema_version="v1",
            input_hash="h" * 64,
        )
        session.add(analysis)
        session.flush()
        vp = persist_viewpoint(
            session,
            principal,
            attached,
            viewpoint_type="interpretation",
            topic_label=title_label,
            statement=f"{title_label}陈述",
            analysis=analysis,
        )
        session.commit()
        return vp


def test_unassign_writes_user_excluded_tombstone_and_reassign_clears_it(
    engine, principal_factory, content_factory
):
    principal = principal_factory()
    factory, app = _make_client(engine, principal)
    content = content_factory()
    vp = _seed(factory, principal, content)

    with TestClient(app) as client:
        created = client.post(
            "/api/v1/research-topics",
            json={"name": "A股流动性", "auto_backfill": False},
        )
        assert created.status_code == 201, created.text
        topic_id = created.json()["topic"]["id"]

        with factory() as session:
            session.add(
                ViewpointTopic(
                    user_id=principal.user_id,
                    viewpoint_id=vp.id,
                    topic_id=created.json()["topic"]["id"] if False else __import__("uuid").UUID(topic_id),
                    assigned_by="ai",
                    excluded=False,
                )
            )
            session.commit()

        removed = client.delete(f"/api/v1/viewpoints/{vp.id}/research-topics/{topic_id}")
        assert removed.status_code == 200
        with factory() as session:
            row = session.scalar(select(ViewpointTopic))
            assert row is not None
            assert row.assigned_by == "user"
            assert row.excluded is True
        tl = client.get(f"/api/v1/research-topics/{topic_id}/timeline").json()
        assert tl["items"] == []

        readded = client.put(f"/api/v1/viewpoints/{vp.id}/research-topics/{topic_id}")
        assert readded.status_code == 200
        with factory() as session:
            row = session.scalar(select(ViewpointTopic))
            assert row.assigned_by == "user"
            assert row.excluded is False
        tl_after = client.get(f"/api/v1/research-topics/{topic_id}/timeline").json()
        assert len(tl_after["items"]) == 1


def test_pool_videos_filters_unassigned_assigned_and_search(
    engine, principal_factory, content_factory
):
    principal = principal_factory()
    factory, app = _make_client(engine, principal)
    c1 = content_factory(title="A股融资保证金", published_at=datetime(2026, 11, 30, 3, 0, tzinfo=UTC))
    c2 = content_factory(title="红果与AI短剧", published_at=datetime(2026, 11, 24, 3, 0, tzinfo=UTC))
    _seed(factory, principal, c1, title_label="保证金下调", core_takeaway="保证金降至80%")
    _seed(factory, principal, c2, title_label="AI短剧出清", core_takeaway="AI短剧质量抬升")

    with TestClient(app) as client:
        topic_id = client.post(
            "/api/v1/research-topics",
            json={"name": "A股流动性", "seed_content_id": str(c1.id), "auto_backfill": False},
        ).json()["topic"]["id"]

        unassigned = client.get("/api/v1/pool/videos", params={"assignment": "unassigned"})
        assert unassigned.status_code == 200
        data = unassigned.json()
        assert data["total_count"] == 2
        assert data["unassigned_count"] == 1
        assert [item["content_id"] for item in data["items"]] == [str(c2.id)]

        assigned = client.get("/api/v1/pool/videos", params={"assignment": "assigned"})
        assert [item["content_id"] for item in assigned.json()["items"]] == [str(c1.id)]
        assert assigned.json()["items"][0]["topics"][0]["id"] == topic_id

        searched = client.get("/api/v1/pool/videos", params={"q": "短剧"})
        assert [item["content_id"] for item in searched.json()["items"]] == [str(c2.id)]

        # Legacy /api/v1/topics remains read-only compatible
        legacy = client.get("/api/v1/topics")
        assert legacy.status_code == 200
