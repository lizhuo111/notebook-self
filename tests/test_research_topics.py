from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.core.errors import ConflictError
from src.db.models import Analysis, Content, LibraryItem, Viewpoint, ViewpointTopic
from src.schemas.research_topics import ResearchTopicCreate, ResearchTopicUpdate
from src.services.research_topics import ResearchTopicService
from tests.viewpoint_helpers import persist_viewpoint


def _seed_video(factory, principal, content, *, core_takeaway=None, viewpoints_spec=None):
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
        vps = []
        for idx, spec in enumerate(viewpoints_spec or [("interpretation", "默认观点")]):
            vtype, label = spec
            vp = persist_viewpoint(
                session,
                principal,
                attached,
                viewpoint_type=vtype,
                topic_label=label,
                statement=f"{label}的详细陈述",
                position=idx,
                analysis=analysis,
            )
            vps.append(vp)
        session.commit()
        return vps


def test_topic_crud_and_delete_preserves_contents_and_viewpoints(engine, principal_factory, content_factory):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    content = content_factory()
    vps = _seed_video(factory, principal, content)
    service = ResearchTopicService(factory)

    created = service.create_topic(
        principal,
        ResearchTopicCreate(name="A股流动性", description="两融与央行", seed_viewpoint_id=vps[0].id, auto_backfill=False),
    )
    assert created.topic.name == "A股流动性"
    assert created.topic.video_count == 1
    assert created.topic.viewpoint_count == 1

    with pytest.raises(ConflictError):
        service.create_topic(principal, ResearchTopicCreate(name="  a股流动性 ", auto_backfill=False))

    updated = service.update_topic(
        principal,
        created.topic.id,
        ResearchTopicUpdate(name="A股流动性与稳市", description="含平准基金"),
    )
    assert updated.topic.name == "A股流动性与稳市"
    assert updated.topic.description == "含平准基金"

    service.delete_topic(principal, created.topic.id)

    assert service.list_topics(principal) == []
    with factory() as session:
        assert session.scalars(select(ViewpointTopic)).all() == []
        assert session.get(Content, content.id) is not None
        assert session.get(Viewpoint, vps[0].id) is not None


def test_timeline_aggregates_multi_viewpoint_video_into_one_node_and_falls_back_headline(
    engine, principal_factory, source_factory, content_factory
):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    source_a = source_factory(name="斯温实验室")
    source_b = source_factory(name="尖峰苏打")
    content_a = content_factory(
        source=source_a,
        title="融资保证金降到80%",
        published_at=datetime(2026, 11, 30, 3, 0, tzinfo=UTC),
    )
    content_b = content_factory(
        source=source_b,
        title="十月复盘",
        published_at=datetime(2026, 10, 20, 3, 0, tzinfo=UTC),
    )
    vps_a = _seed_video(
        factory,
        principal,
        content_a,
        core_takeaway=None,
        viewpoints_spec=[
            ("interpretation", "保证金下调机制"),
            ("prediction", "理论打开4000亿增量空间"),
            ("interpretation", "内需政策关联"),
        ],
    )
    vps_b = _seed_video(
        factory,
        principal,
        content_b,
        core_takeaway="十月市场流动性复盘",
        viewpoints_spec=[("interpretation", "十月流动性解读")],
    )

    service = ResearchTopicService(factory)
    topic_a = service.create_topic(principal, ResearchTopicCreate(name="A股流动性", auto_backfill=False)).topic
    topic_b = service.create_topic(principal, ResearchTopicCreate(name="国内内需", auto_backfill=False)).topic

    service.assign_viewpoint(principal, vps_a[0].id, topic_a.id)
    service.assign_viewpoint(principal, vps_a[1].id, topic_a.id)
    service.assign_viewpoint(principal, vps_a[2].id, topic_b.id)
    service.assign_content(principal, content_b.id, topic_a.id)

    timeline = service.get_timeline(principal, topic_a.id)
    assert len(timeline.items) == 2
    assert timeline.available_months == ["2026-11", "2026-10"]
    assert {s.source_id for s in timeline.available_sources} == {source_a.id, source_b.id}

    node_a = timeline.items[0]
    assert node_a.content_id == content_a.id
    assert node_a.viewpoint_count == 2
    assert node_a.all_viewpoint_count == 3
    assert node_a.has_prediction is True
    assert node_a.headline == "理论打开4000亿增量空间"
    assert node_a.other_topic_ids == [topic_b.id]

    only_pred = service.get_timeline(principal, topic_a.id, only_predictions=True)
    assert [n.content_id for n in only_pred.items] == [content_a.id]

    oct_only = service.get_timeline(principal, topic_a.id, month="2026-10")
    assert [n.content_id for n in oct_only.items] == [content_b.id]

    source_only = service.get_timeline(principal, topic_a.id, source_id=source_b.id)
    assert [n.content_id for n in source_only.items] == [content_b.id]


def test_update_topic_rescan_enqueues_new_job_when_previous_backfill_is_already_running(
    engine, principal_factory
):
    from src.db.models import Job

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    principal = principal_factory()
    service = ResearchTopicService(factory)

    created = service.create_topic(principal, ResearchTopicCreate(name="旧名", description="旧说明", auto_backfill=True))
    first_job_id = created.backfill_job_id
    assert first_job_id is not None

    # Simulate worker already running with old name/description
    with factory() as session:
        running = session.get(Job, first_job_id)
        running.status = "running"
        session.commit()

    updated = service.update_topic(
        principal,
        created.topic.id,
        ResearchTopicUpdate(name="新名", description="新说明", rescan=True),
    )
    assert updated.backfill_job_id is not None
    assert updated.backfill_job_id != first_job_id
