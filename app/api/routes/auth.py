"""Username/password authentication endpoints for the first self-hosted release."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.persistence.models import User
from app.services.auth import SESSION_COOKIE, authenticate, create_session, create_user, revoke_session


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=128)
    password: str = Field(min_length=8, max_length=256)

    @field_validator("username", "password")
    @classmethod
    def non_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


def create_auth_router() -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.post("/register")
    def register(body: Credentials, request: Request, response: Response, session: Session = Depends(get_database_session)):
        try:
            user = create_user(session, body.username, body.password)
            session.commit()
        except ValueError:
            session.rollback()
            return Response(content='{"error":"username_unavailable"}', status_code=409, media_type="application/json")
        token = create_session(session, user)
        session.commit()
        response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=request.url.scheme == "https", samesite="lax", max_age=14 * 86400)
        return {"user": {"username": user.username, "role": user.role}}

    @router.post("/login")
    def login(body: Credentials, request: Request, response: Response, session: Session = Depends(get_database_session)):
        user = authenticate(session, body.username, body.password)
        if user is None:
            return Response(content='{"error":"invalid_credentials"}', status_code=401, media_type="application/json")
        token = create_session(session, user)
        session.commit()
        response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=request.url.scheme == "https", samesite="lax", max_age=14 * 86400)
        return {"user": {"username": user.username, "role": user.role}}

    @router.post("/logout")
    def logout(request: Request, response: Response, session: Session = Depends(get_database_session)):
        revoke_session(session, request.cookies.get(SESSION_COOKIE))
        session.commit()
        response.delete_cookie(SESSION_COOKIE)
        return {"logged_out": True}

    @router.get("/me")
    def me(request: Request, session: Session = Depends(get_database_session)):
        user = request.state.current_user if hasattr(request.state, "current_user") else None
        if user is None:
            from app.services.auth import get_user_by_token
            user = get_user_by_token(session, request.cookies.get(SESSION_COOKIE))
        if user is None:
            return Response(content='{"error":"authentication_required"}', status_code=401, media_type="application/json")
        return {"user": {"username": user.username, "role": user.role}}

    return router
