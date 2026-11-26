from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from src.adapters.articles.base import ArticleExtractionError
from src.api.deps import get_current_principal
from src.schemas.auth import Principal
from src.schemas.imports import ImportedContentView, WeChatImportRequest, WeChatImportResult
from src.services.imports import ImportService


router = APIRouter(tags=["imports"])


def get_import_service(request: Request) -> ImportService:
    return request.app.state.import_service


@router.post("/imports/wechat", response_model=list[WeChatImportResult])
def import_wechat(
    payload: WeChatImportRequest,
    principal: Principal = Depends(get_current_principal),
    service: ImportService = Depends(get_import_service),
):
    results = []
    for url in payload.urls:
        try:
            content = service.import_wechat(principal, url)
            results.append(WeChatImportResult(url=url, content=ImportedContentView.model_validate(content), error=None))
        except ArticleExtractionError as error:
            results.append(WeChatImportResult(url=url, content=None, error=str(error)))
    return results


@router.post("/imports/local", response_model=ImportedContentView, status_code=status.HTTP_201_CREATED)
async def import_local(
    file: UploadFile = File(...),
    source_name: str = Form("个人材料"),
    source_url: str | None = Form(None),
    published_at: datetime | None = Form(None),
    principal: Principal = Depends(get_current_principal),
    service: ImportService = Depends(get_import_service),
):
    try:
        text = (await file.read()).decode("utf-8-sig")
        content = service.import_local(
            principal,
            file.filename or "本地文章.txt",
            text,
            source_name,
            source_url=source_url,
            published_at=published_at,
        )
        return ImportedContentView.model_validate(content)
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=400, detail="本地文件必须使用 UTF-8 编码") from error
    except ArticleExtractionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
