from fastapi import FastAPI

from src.api.routes import imports, sources, videos
from src.services.imports import ImportService
from src.services.sources import SourceService


def create_app(
    source_service: SourceService | None = None,
    import_service: ImportService | None = None,
) -> FastAPI:
    app = FastAPI(title="政经观点追踪", version="1.0.0")
    app.state.source_service = source_service or SourceService()
    app.state.import_service = import_service or ImportService()
    app.include_router(sources.router, prefix="/api/v1")
    app.include_router(videos.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    return app
