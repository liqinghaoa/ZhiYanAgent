"""Minimal FastAPI bootstrap for the Zhiyan Agent application."""

from __future__ import annotations

from fastapi import FastAPI

from app.api.routes.health import create_health_router
from app.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API shell with no business, database, or external dependencies."""
    active_settings = settings or get_settings()
    application = FastAPI(
        title="智研工坊 AG00",
        version="0.1.0-dev",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.include_router(create_health_router(active_settings.app_env))
    return application


app = create_app()
