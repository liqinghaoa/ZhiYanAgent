"""Authentication dependencies shared by the web and project APIs."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from app.api.dependencies import get_database_session
from app.persistence.models import User
from app.services.auth import SESSION_COOKIE, get_user_by_token


def current_user(request: Request, session=Depends(get_database_session)) -> User | None:
    user = get_user_by_token(session, request.cookies.get(SESSION_COOKIE))
    request.state.current_user = user
    return user


def require_current_user(request: Request, session=Depends(get_database_session)) -> User | None:
    user = get_user_by_token(session, request.cookies.get(SESSION_COOKIE))
    request.state.current_user = user
    auth_required = bool(getattr(request.app.state, "auth_required", False))
    if auth_required and user is None:
        raise HTTPException(status_code=401, detail="authentication_required")
    project_id = request.path_params.get("project_id")
    if auth_required and project_id is not None:
        from app.persistence.models import Project
        project = session.get(Project, project_id)
        if project is None or project.owner_user_id != user.id:  # type: ignore[union-attr]
            raise HTTPException(status_code=404, detail="project_not_found")
    return user
