from fastapi import FastAPI

from src.api.routes import briefs, contents, imports, jobs, sources, videos, viewpoints
from src.services.briefs import BriefService
from src.services.content_queries import ContentQueryService
from src.services.imports import ImportService
from src.services.sources import SourceService
from src.services.viewpoints import ViewpointService


def create_app(
    source_service: SourceService | None = None,
    import_service: ImportService | None = None,
    viewpoint_service: ViewpointService | None = None,
    content_query_service: ContentQueryService | None = None,
    brief_service: BriefService | None = None,
) -> FastAPI:
    app = FastAPI(title="政经观点追踪", version="1.0.0")
    app.state.source_service = source_service or SourceService()
    app.state.import_service = import_service or ImportService()
    app.state.viewpoint_service = viewpoint_service or ViewpointService()
    app.state.content_query_service = content_query_service or ContentQueryService()
    app.state.brief_service = brief_service or BriefService()
    app.include_router(sources.router, prefix="/api/v1")
    app.include_router(videos.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(viewpoints.router, prefix="/api/v1")
    app.include_router(contents.router, prefix="/api/v1")
    app.include_router(briefs.router, prefix="/api/v1")
    app.include_router(jobs.router, prefix="/api/v1")
    return app
