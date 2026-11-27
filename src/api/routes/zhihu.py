from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.adapters.sources.registry import UnsupportedSourceError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.sources import ZhihuAnswersImportRequest, ZhihuImportRequest
from src.services.sources import SourceService

router = APIRouter(tags=["imports"])


def _content_view(content):
    return {
        "id": content.id,
        "source_id": content.source_id,
        "external_id": content.external_id,
        "title": content.title,
        "canonical_url": content.canonical_url,
        "availability": content.availability,
        "content_type": content.content_type,
    }


@router.post("/imports/zhihu", status_code=status.HTTP_201_CREATED)
def import_zhihu(
    payload: ZhihuImportRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
):
    service: SourceService = request.app.state.source_service
    try:
        content = service.import_article(principal, payload.url)
        return _content_view(content)
    except UnsupportedSourceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/imports/zhihu/answers", status_code=status.HTTP_201_CREATED)
def import_zhihu_answers(
    payload: ZhihuAnswersImportRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
):
    service: SourceService = request.app.state.source_service
    result = service.import_zhihu_answers(principal, payload.name, payload.limit)
    return {
        "source": {
            "source_id": result.source.id,
            "name": result.source.name,
            "canonical_url": result.source.canonical_url,
        },
        "items": [_content_view(content) for content in result.items],
        "errors": result.errors,
    }
