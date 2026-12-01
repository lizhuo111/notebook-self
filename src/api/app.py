from pathlib import Path
import time

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from src.adapters.auth.platforms import PlatformSessionStore
from src.api.deps import get_current_principal, require_mobile_access
from src.api.routes import batches, briefs, contents, imports, jobs, platform_auth, research_topics, setup, sources, videos, viewpoints, zhihu
from src.bootstrap import ApplicationServices, build_services
from src.config import get_settings
from src.logging_config import get_logger
from src.services.batches import BatchService

api_logger = get_logger("api")
from src.services.bilibili_qr import BilibiliQRService
from src.services.briefs import BriefService
from src.services.content_queries import ContentQueryService
from src.services.imports import ImportService
from src.services.platform_auth import PlatformAuthService
from src.services.research_topics import ResearchTopicService
from src.services.setup import SetupService
from src.services.sources import SourceService
from src.services.topic_ai import TopicAIService
from src.services.viewpoints import ViewpointService

ASSET_SUFFIXES = {".html", ".js", ".css", ".json", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2", ".map"}


def create_app(
    source_service: SourceService | None = None,
    import_service: ImportService | None = None,
    viewpoint_service: ViewpointService | None = None,
    content_query_service: ContentQueryService | None = None,
    brief_service: BriefService | None = None,
    batch_service: BatchService | None = None,
    *,
    services: ApplicationServices | None = None,
    static_dir: Path | None = None,
) -> FastAPI:
    app = FastAPI(title="政经观点追踪", version="1.0.0")
    runtime_settings = services.settings if services is not None else None
    mobile_token_value = runtime_settings.mobile_access_token if runtime_settings is not None else get_settings().mobile_access_token
    mobile_token = mobile_token_value.get_secret_value().strip() if mobile_token_value else ""
    require_for_loopback = (
        runtime_settings.public_access_token_required
        if runtime_settings is not None
        else get_settings().public_access_token_required
    )
    @app.middleware("http")
    async def guard_mobile_access(request, call_next):
        is_api = request.url.path.startswith("/api/")
        started = time.perf_counter() if is_api else 0.0
        if is_api and request.method != "OPTIONS":
            try:
                require_mobile_access(request, mobile_token, require_for_loopback=require_for_loopback)
            except HTTPException as error:
                api_logger.warning(
                    "http.rejected method=%s path=%s status=%s",
                    request.method,
                    request.url.path,
                    error.status_code,
                )
                return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
        response = await call_next(request)
        if is_api and request.method != "OPTIONS":
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            log = api_logger.warning if response.status_code >= 500 else api_logger.info
            log(
                "http.request method=%s path=%s status=%s elapsed_ms=%s",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
        return response

    if mobile_token:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["https://localhost", "capacitor://localhost", "http://localhost"],
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Accept", "Content-Type", "X-Notebook-Token"],
        )

    app.state.runtime_health = services.health if services is not None else None
    app.state.settings = runtime_settings
    app.state.session_factory = services.session_factory if services is not None else None
    if services is not None:
        app.state.setup_service = services.setup_service
        app.state.platform_auth_service = services.platform_auth_service
        app.state.bilibili_qr_service = services.bilibili_qr_service
        app.state.source_service = services.source_service
        app.state.import_service = services.import_service
        app.state.viewpoint_service = services.viewpoint_service
        app.state.content_query_service = services.content_query_service
        app.state.brief_service = services.brief_service
        app.state.batch_service = services.batch_service
        app.state.research_topic_service = services.research_topic_service
        app.state.topic_ai_service = services.topic_ai_service
        app.dependency_overrides[get_current_principal] = services.principal
    else:
        app.state.setup_service = SetupService()
        app.state.platform_auth_service = PlatformAuthService()
        app.state.bilibili_qr_service = BilibiliQRService()
        app.state.source_service = source_service or SourceService()
        app.state.import_service = import_service or ImportService()
        app.state.viewpoint_service = viewpoint_service or ViewpointService()
        app.state.content_query_service = content_query_service or ContentQueryService()
        app.state.brief_service = brief_service or BriefService()
        app.state.batch_service = batch_service or BatchService()
        app.state.research_topic_service = ResearchTopicService()
        app.state.topic_ai_service = TopicAIService()
    app.include_router(sources.router, prefix="/api/v1")
    app.include_router(videos.router, prefix="/api/v1")
    app.include_router(zhihu.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(viewpoints.router, prefix="/api/v1")
    app.include_router(contents.router, prefix="/api/v1")
    app.include_router(briefs.router, prefix="/api/v1")
    app.include_router(batches.router, prefix="/api/v1")
    app.include_router(research_topics.router, prefix="/api/v1")
    app.include_router(jobs.router, prefix="/api/v1")
    app.include_router(setup.router, prefix="/api/v1")
    app.include_router(platform_auth.router, prefix="/api/v1")

    from src.core.errors import AppError

    @app.exception_handler(AppError)
    def handle_app_error(_, error: AppError):
        return JSONResponse(status_code=error.status_code, content={"detail": str(error)})

    @app.get("/api/v1/health", include_in_schema=False)
    def health():
        workers = app.state.runtime_health.snapshot() if app.state.runtime_health is not None else {}
        return {"status": "ok", "workers": workers}

    root = (static_dir or Path(__file__).resolve().parents[2] / "web" / "dist").resolve()

    @app.get("/{requested_path:path}", include_in_schema=False)
    def production_frontend(requested_path: str):
        if requested_path == "api" or requested_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / requested_path).resolve()
        if not candidate.is_relative_to(root):
            raise HTTPException(status_code=404, detail="Not Found")
        if requested_path and candidate.is_file():
            if candidate.suffix.lower() not in ASSET_SUFFIXES:
                raise HTTPException(status_code=404, detail="Not Found")
            return FileResponse(candidate)
        index = root / "index.html"
        if index.is_file():
            return FileResponse(index)
        raise HTTPException(status_code=404, detail="前端尚未构建，请运行 npm --prefix web run build")

    return app
