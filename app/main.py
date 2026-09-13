"""Minimal FastAPI bootstrap for the Zhiyan Agent application."""

from __future__ import annotations

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.health import create_health_router
from app.api.routes.auth import create_auth_router
from app.api.routes.projects import create_projects_router
from app.api.routes.web import create_web_router
from app.api.routes.chat import create_chat_router, create_runs_router
from app.api.dependencies import (
    Ag01ClientLeaseFactory,
    DemoAgentClientLeaseFactory,
    create_ag01_client_lease_factory,
    create_demo_agent_client_lease_factory,
)
from app.core.config import Settings, get_settings
from app.persistence.database import create_engine_from_settings, create_session_factory
from app.services.router import DeterministicRouter


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    ag01_client_lease_factory: Ag01ClientLeaseFactory | None = None,
    demo_agent_client_lease_factory: DemoAgentClientLeaseFactory | None = None,
    router: object | None = None,
) -> FastAPI:
    """Create the local web entry without migrations, Agent calls, or startup database work."""
    active_settings = settings or get_settings()
    application = FastAPI(
        title="智研工坊 AG00",
        version="0.1.0-dev",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.session_factory = session_factory or create_session_factory(
        create_engine_from_settings(active_settings)
    )
    application.state.ag01_client_lease_factory = (
        ag01_client_lease_factory or create_ag01_client_lease_factory(active_settings)
    )
    application.state.demo_agent_client_lease_factory = (
        demo_agent_client_lease_factory or create_demo_agent_client_lease_factory(active_settings)
    )
    application.state.router = router if router is not None else DeterministicRouter()
    application.state.auth_required = active_settings.app_env == "release"
    application.state.settings = active_settings
    application.state.background_run_executor = ThreadPoolExecutor(
        max_workers=4, thread_name_prefix="zhiyan-agent-run"
    )
    application.include_router(create_health_router(active_settings.app_env))
    application.include_router(create_auth_router())
    application.include_router(create_projects_router())
    application.include_router(create_web_router())
    application.include_router(create_chat_router())
    application.include_router(create_runs_router())  # P052：产物导出，无前缀直挂（/api/runs/{run_id}/export.md）
    application.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")
    return application


app = create_app()
