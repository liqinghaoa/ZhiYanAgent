"""Minimal project lifecycle JSON API for the P5-1 web entry page."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, Request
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
from app.schemas.enums import ErrorCode, TaskType
from app.schemas.project import ProjectProfileUpdate
from app.schemas.router import RouterDecisionStatus, RouterRouteTarget, RoutingInput
from app.services.ag01_execution import execute_ag01_request
from app.services.context_resolution import resolve_project_context
from app.services.request_preparation import prepare_ag01_request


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


class ResearchInsightRequest(BaseModel):
    """Page-only input for one explicit research-insight request."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    user_query: str
    requested_language: str = "zh-CN"

    @field_validator("session_id", "user_query")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-empty string")
        return normalized_value


class PendingUpdateDisplay(BaseModel):
    """Minimal browser display projection; it never exposes MemoryUpdate.new_value."""

    model_config = ConfigDict(extra="forbid")

    update_id: str
    target_collection: str
    reason: str
    source_agent: str
    created_at: datetime
    confirmation_status: str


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

    @router.post("/{project_id}/research-insight", response_model=None)
    def run_research_insight(
        project_id: ProjectId,
        body: ResearchInsightRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Prepare and execute only an explicit AG01 request, committing its safe audit result."""
        repository = ProjectMemoryRepository(session)
        project_context = repository.get_project_context(project_id)
        context_snapshot = repository.get_context_snapshot(project_id)
        if project_context is None or context_snapshot is None:
            return _error_response([_project_not_found_error()], status_code=404)

        router_decision = request.app.state.router.decide(
            RoutingInput(
                task_type=TaskType.RESEARCH_INSIGHT,
                project_id=project_context.project_id,
                project_stage=project_context.project_stage,
                research_topic=project_context.research_topic,
                research_background=project_context.research_background,
                has_parseable_document=False,
                requested_tasks=[
                    "literature_evidence",
                    "method_comparison",
                    "research_gap",
                    "candidate_innovations",
                ],
            )
        )
        preparation = prepare_ag01_request(
            Ag00UserInput(
                user_query=body.user_query,
                project_id=project_context.project_id,
                session_id=body.session_id,
                input_files=[],
                requested_language=body.requested_language,
            ),
            project_context,
            context_snapshot,
            router_decision,
        )
        if preparation.agent_request is None:
            preparation_errors = preparation.errors or (
                [_missing_research_info_error(router_decision.missing_fields)]
                if preparation.status.value == "need_user_input"
                else []
            )
            return _not_called_research_insight_payload(
                preparation.status.value,
                preparation_errors,
                router_decision.missing_fields,
                repository.list_pending_updates(project_id),
                project_context.project_version,
            )

        client, close_client = request.app.state.ag01_client_lease_factory()
        try:
            execution = execute_ag01_request(
                preparation.agent_request,
                client=client,
                repository=repository,
                session=session,
            )
            session.commit()
        except Exception:
            session.rollback()
            return _error_response([_safe_execution_failure_error()], status_code=500)
        finally:
            if close_client is not None:
                close_client()

        response = execution.call_result.agent_response
        combined_errors = [*execution.errors]
        if response is not None:
            combined_errors.extend(response.errors)
        refreshed_context = repository.get_project_context(project_id)
        return {
            "call_state": execution.call_result.call_state.value,
            "response_status": response.status.value if response is not None else None,
            "summary_text": response.summary_text if response is not None else None,
            "artifact_count": len(response.artifacts) if response is not None else 0,
            "evidence_count": len(response.evidence) if response is not None else 0,
            "memory_update_count": len(response.memory_updates) if response is not None else 0,
            "warning_count": len(response.warnings) if response is not None else 0,
            "error_count": len(combined_errors),
            "warnings": [warning.model_dump(mode="json") for warning in (response.warnings if response else [])],
            "errors": _safe_errors(combined_errors),
            "new_pending_count": len(execution.staged_update_ids),
            "pending_update_count": len(repository.list_pending_updates(project_id)),
            "project_version": refreshed_context.project_version if refreshed_context is not None else project_context.project_version,
            "ai_generated_notice": _AI_GENERATED_NOTICE,
        }

    @router.get("/{project_id}/pending-updates", response_model=None)
    def list_pending_updates(
        project_id: ProjectId,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Return only safe display metadata for this project's currently pending suggestions."""
        repository = ProjectMemoryRepository(session)
        if repository.get_project_context(project_id) is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {
            "pending_updates": [
                PendingUpdateDisplay(
                    update_id=record.update_id,
                    target_collection=record.memory_update.target_collection,
                    reason=record.memory_update.reason,
                    source_agent=record.source_agent,
                    created_at=record.created_at,
                    confirmation_status=record.memory_update.confirmation_status.value,
                ).model_dump(mode="json")
                for record in repository.list_pending_updates(project_id)
            ]
        }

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


_AI_GENERATED_NOTICE = (
    "本内容由AI辅助生成，仅供科研参考，需由研究人员结合原始文献、实验数据和专业判断进行复核。"
)


def _not_called_research_insight_payload(
    status: str,
    errors: list[ErrorItem],
    missing_fields: list[str],
    pending_updates: list[object],
    project_version: int,
) -> dict:
    """Return a browser-safe pre-call block without creating request IDs or traces."""
    return {
        "call_state": "not_called",
        "response_status": None,
        "summary_text": None,
        "artifact_count": 0,
        "evidence_count": 0,
        "memory_update_count": 0,
        "warning_count": 0,
        "error_count": len(errors),
        "warnings": [],
        "errors": _safe_errors(errors),
        "missing_fields": missing_fields,
        "preparation_status": status,
        "new_pending_count": 0,
        "pending_update_count": len(pending_updates),
        "project_version": project_version,
        "ai_generated_notice": _AI_GENERATED_NOTICE,
    }


def _safe_execution_failure_error() -> ErrorItem:
    """Do not expose internal exception text, request JSON, or vendor details to the page."""
    return ErrorItem(
        error_code=ErrorCode.SUBFLOW_FAILED,
        message="研究洞察执行未完成。",
        field=None,
        recoverable=True,
        suggested_action="请稍后重试或检查项目研究信息。",
    )


def _missing_research_info_error(missing_fields: list[str]) -> ErrorItem:
    """Give the page one public, actionable error when Router only supplied field paths."""
    return ErrorItem(
        error_code=ErrorCode.MISSING_REQUIRED_FIELD,
        message="研究洞察需要先补充必填研究信息。",
        field=missing_fields[0] if missing_fields else None,
        recoverable=True,
        suggested_action="补充研究主题、研究背景或可解析文档后再运行研究洞察。",
    )


def _safe_errors(errors: list[ErrorItem] | tuple[ErrorItem, ...]) -> list[dict]:
    """Serialize only public ErrorItem fields for page display."""
    return [error.model_dump(mode="json") for error in errors]
