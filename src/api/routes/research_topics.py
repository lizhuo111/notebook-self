from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.contents import JobView
from src.schemas.research_topics import (
    PoolVideoPage,
    ResearchTopicCreate,
    ResearchTopicMutationResponse,
    ResearchTopicUpdate,
    ResearchTopicView,
    SynthesizeTopicRequest,
    TopicSynthesisView,
    TopicTimelineResponse,
)
from src.services.research_topics import ResearchTopicService
from src.services.topic_ai import TopicAIService

router = APIRouter(tags=["research-topics"])


def get_research_topic_service(request: Request) -> ResearchTopicService:
    return request.app.state.research_topic_service


def get_topic_ai_service(request: Request) -> TopicAIService:
    return request.app.state.topic_ai_service


@router.get("/research-topics", response_model=list[ResearchTopicView])
def list_research_topics(
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.list_topics(principal)


@router.post("/research-topics", response_model=ResearchTopicMutationResponse, status_code=status.HTTP_201_CREATED)
def create_research_topic(
    payload: ResearchTopicCreate,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.create_topic(principal, payload)


@router.patch("/research-topics/{topic_id}", response_model=ResearchTopicMutationResponse)
def update_research_topic(
    topic_id: UUID,
    payload: ResearchTopicUpdate,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.update_topic(principal, topic_id, payload)


@router.delete("/research-topics/{topic_id}")
def delete_research_topic(
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.delete_topic(principal, topic_id)


@router.post("/research-topics/{topic_id}/backfill", response_model=JobView, status_code=status.HTTP_202_ACCEPTED)
def backfill_research_topic(
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return JobView.model_validate(service.enqueue_backfill(principal, topic_id))


@router.post("/research-topics/{topic_id}/synthesize", response_model=TopicSynthesisView)
def synthesize_research_topic(
    topic_id: UUID,
    payload: SynthesizeTopicRequest | None = None,
    principal: Principal = Depends(get_current_principal),
    ai_service: TopicAIService = Depends(get_topic_ai_service),
):
    force = payload.force if payload is not None else False
    return ai_service.synthesize_topic(principal, topic_id, force=force)


@router.get("/research-topics/{topic_id}/timeline", response_model=TopicTimelineResponse)
def get_research_topic_timeline(
    topic_id: UUID,
    source_id: UUID | None = None,
    month: str | None = None,
    only_predictions: bool = False,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.get_timeline(
        principal,
        topic_id,
        source_id=source_id,
        month=month,
        only_predictions=only_predictions,
        cursor=cursor,
        limit=limit,
    )


@router.get("/pool/videos", response_model=PoolVideoPage)
def list_pool_videos(
    assignment: Literal["all", "unassigned", "assigned"] = "all",
    source_id: UUID | None = None,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.list_pool_videos(
        principal,
        assignment=assignment,
        source_id=source_id,
        search=q,
        cursor=cursor,
        limit=limit,
    )


@router.put("/contents/{content_id}/research-topics/{topic_id}")
def assign_content_to_topic(
    content_id: UUID,
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.assign_content(principal, content_id, topic_id)


@router.delete("/contents/{content_id}/research-topics/{topic_id}")
def unassign_content_from_topic(
    content_id: UUID,
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.unassign_content(principal, content_id, topic_id)


@router.put("/viewpoints/{viewpoint_id}/research-topics/{topic_id}")
def assign_viewpoint_to_topic(
    viewpoint_id: UUID,
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.assign_viewpoint(principal, viewpoint_id, topic_id)


@router.delete("/viewpoints/{viewpoint_id}/research-topics/{topic_id}")
def unassign_viewpoint_from_topic(
    viewpoint_id: UUID,
    topic_id: UUID,
    principal: Principal = Depends(get_current_principal),
    service: ResearchTopicService = Depends(get_research_topic_service),
):
    return service.unassign_viewpoint(principal, viewpoint_id, topic_id)
