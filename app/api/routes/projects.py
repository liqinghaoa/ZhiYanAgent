"""Minimal project lifecycle JSON API for the P5-1 web entry page."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.dependencies import get_database_session
from app.persistence.repositories import (
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
)
from app.schemas.common import ErrorItem, ProjectId
from app.schemas.entry import Ag00UserInput
from app.schemas.enums import ErrorCode
from app.schemas.project import ProjectProfileUpdate
from app.services.context_resolution import resolve_project_context


class ResolveProjectRequest(BaseModel):
    """Page-only project selector; it is not an AgentRequest or public Agent contract."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    project_id: ProjectId | None = None

    @field_validator("session_id")
    @classmethod
    def require_non_blank_session_id(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-empty string")
        return normalized_value


def create_projects_router() -> APIRouter:
    """Create the small JSON API without embedding SQL in route handlers."""
    router = APIRouter(prefix="/api/projects", tags=["projects"])

    @router.post("/resolve", response_model=None)
    def resolve_project(
        body: ResolveProjectRequest,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        repository = ProjectMemoryRepository(session)
        resolved = resolve_project_context(
            Ag00UserInput(
                user_query="网页项目入口",
                project_id=body.project_id,
                session_id=body.session_id,
                input_files=[],
            ),
            repository,
        )
        if resolved.resolution_status.value == "failed":
            session.rollback()
            return _error_response(resolved.errors, status_code=404)
        session.commit()
        return resolved.model_dump(mode="json")

    @router.get("/{project_id}", response_model=None)
    def get_project(project_id: ProjectId, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        context = ProjectMemoryRepository(session).get_project_context(project_id)
        if context is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return context.model_dump(mode="json")

    @router.patch("/{project_id}/profile", response_model=None)
    def update_project_profile(
        project_id: ProjectId,
        body: ProjectProfileUpdate,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        repository = ProjectMemoryRepository(session)
        try:
            result = repository.update_project_profile(project_id, body)
            session.commit()
        except ProjectNotFoundError:
            session.rollback()
            return _error_response([_project_not_found_error()], status_code=404)
        except ProjectVersionConflictError:
            session.rollback()
            return _error_response([_project_version_conflict_error()], status_code=409)
        return {
            "project_context": result.project_context.model_dump(mode="json"),
            "applied": result.applied,
            "changed_fields": list(result.changed_fields),
            "project_version": result.project_context.project_version,
            "version_record": (
                result.version_record.model_dump(mode="json") if result.version_record is not None else None
            ),
        }

    @router.get("/{project_id}/review", response_model=None)
    def get_project_review(
        project_id: ProjectId,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        review = ProjectMemoryRepository(session).get_project_review(project_id)
        if review is None:
            return _error_response([_project_not_found_error()], status_code=404)
        payload = asdict(review)
        if review.latest_version_record is not None:
            payload["latest_version_record"] = review.latest_version_record.model_dump(mode="json")
        return payload

    return router


def _error_response(errors: list[ErrorItem], *, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"errors": [error.model_dump(mode="json") for error in errors]},
    )


def _project_not_found_error() -> ErrorItem:
    return ErrorItem(
        error_code=ErrorCode.PROJECT_NOT_FOUND,
        message="The requested project does not exist.",
        field="project_id",
        recoverable=True,
        suggested_action="Verify the project ID before continuing.",
    )


def _project_version_conflict_error() -> ErrorItem:
    return ErrorItem(
        error_code=ErrorCode.PROJECT_VERSION_CONFLICT,
        message="The project changed before this update was saved.",
        field="base_project_version",
        recoverable=True,
        suggested_action="Refresh the project before saving again.",
    )
