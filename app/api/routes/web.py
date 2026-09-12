"""HTML shell for the P5-1 project entry workflow."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates


TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parents[2] / "templates"))


def create_web_router() -> APIRouter:
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        if getattr(request.app.state, "auth_required", False) and not request.cookies.get("zhiyan_session"):
            return RedirectResponse("/login", status_code=303)  # type: ignore[return-value]
        return TEMPLATES.TemplateResponse(request, "index.html")

    @router.get("/app")
    def app_home(request: Request) -> RedirectResponse:
        if getattr(request.app.state, "auth_required", False) and not request.cookies.get("zhiyan_session"):
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/", status_code=303)

    @router.get("/project/{project_id}", response_class=HTMLResponse)
    def project_detail(request: Request, project_id: str) -> HTMLResponse:
        if getattr(request.app.state, "auth_required", False) and not request.cookies.get("zhiyan_session"):
            return RedirectResponse("/login", status_code=303)  # type: ignore[return-value]
        return TEMPLATES.TemplateResponse(request, "index.html", {"project_id": project_id})

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, "login.html")

    @router.get("/register", response_class=HTMLResponse)
    def register_page(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, "register.html")

    return router
