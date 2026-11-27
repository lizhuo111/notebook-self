from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.adapters.sources.registry import UnsupportedSourceError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.sources import VideoImportRequest
from src.services.sources import SourceService


router = APIRouter(tags=["imports"])


@router.post("/imports/video", status_code=status.HTTP_201_CREATED)
def import_video(
    payload: VideoImportRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
):
    service: SourceService = request.app.state.source_service
    try:
        content = service.import_video(principal, payload.url, asr_provider=payload.asr_provider)
        return {
            "id": content.id,
            "source_id": content.source_id,
            "external_id": content.external_id,
            "title": content.title,
            "canonical_url": content.canonical_url,
            "availability": content.availability,
        }
    except UnsupportedSourceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
