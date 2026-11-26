from fastapi import FastAPI

from src.api.routes import sources, videos
from src.services.sources import SourceService


def create_app(source_service: SourceService | None = None) -> FastAPI:
    app = FastAPI(title="政经观点追踪", version="1.0.0")
    app.state.source_service = source_service or SourceService()
    app.include_router(sources.router, prefix="/api/v1")
    app.include_router(videos.router, prefix="/api/v1")
    return app
