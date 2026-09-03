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
    DuplicateProjectObjectError,
    PendingUpdateDecisionStateError,
    PendingUpdateNotFoundError,
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
    TargetObjectMismatchError,
    UnsupportedMemoryUpdateError,
)
from app.schemas.common import ErrorItem, ProjectId
from app.schemas.entry import Ag00UserInput
from app.schemas.enums import ErrorCode, TaskType
from app.schemas.project import ProjectProfileUpdate
from app.schemas.router import RouterDecisionStatus, RouterRouteTarget, RoutingInput
from app.services.ag01_execution import execute_ag01_request
from app.services.context_resolution import resolve_project_context
from app.services.demo_agents import (
    DemoPrerequisiteError,
    build_demo_agent_request,
    build_linked_demo_agent_request,
    get_demo_agent_spec,
)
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


class DemoAgentRequest(BaseModel):
    """Page-only control for an explicit fixed AG01--AG04 demo template."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    requested_language: str = "zh-CN"

    @field_validator("session_id")
    @classmethod
    def require_non_blank_session_id(cls, value: str) -> str:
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


class PendingUpdateDecisionRequest(BaseModel):
    """Optional non-sensitive note for one local demonstration decision."""

    model_config = ConfigDict(extra="forbid")

    processing_note: str | None = None

    @field_validator("processing_note")
    @classmethod
    def normalize_optional_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized_value = value.strip()
        return normalized_value or None


class PendingUpdateBatchDecisionRequest(BaseModel):
    """Page-only request for confirming one same-version batch of proposals."""

    model_config = ConfigDict(extra="forbid")

    update_ids: list[str] = Field(min_length=1)
    processing_note: str | None = None

    @field_validator("update_ids")
    @classmethod
    def normalize_update_ids(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("update_ids must contain unique non-blank values")
        return normalized

    @field_validator("processing_note")
    @classmethod
    def normalize_optional_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized_value = value.strip()
        return normalized_value or None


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
            "failure_category": (execution.call_result.failure_category.value if execution.call_result.failure_category else None),
            "http_status": execution.call_result.http_status,
            "correlation_checks": execution.call_result.correlation_checks,
            "response_status": response.status.value if response is not None else None,
            "summary_text": response.summary_text if response is not None else None,
            "artifacts": _display_artifacts(response),
            "evidence": _display_evidence(response),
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
            "elapsed_ms": _elapsed_ms(execution.trace_record.started_at, execution.trace_record.completed_at),
            "trace_persisted": True,
            "ai_generated_notice": _AI_GENERATED_NOTICE,
        }

    @router.post("/{project_id}/demo-agents/{agent_key}", response_model=None)
    def run_demo_agent(
        project_id: ProjectId,
        agent_key: str,
        body: DemoAgentRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Run one explicit AG01--AG04 fixed template and stage, never auto-write, proposals."""
        spec = get_demo_agent_spec(agent_key)
        if spec is None:
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.UNSUPPORTED_TASK_TYPE,
                        message="The requested fixed demo Agent is unavailable.",
                        field="agent_key",
                        recoverable=True,
                        suggested_action="Select AG01, AG02, AG03, or AG04 from the fixed Demo controls.",
                    )
                ],
                status_code=404,
            )
        repository = ProjectMemoryRepository(session)
        project_context = repository.get_project_context(project_id)
        context_snapshot = repository.get_context_snapshot(project_id)
        if project_context is None or context_snapshot is None:
            return _error_response([_project_not_found_error()], status_code=404)

        formal_objects = repository.get_objects(project_id) or []
        execution_mode = "fixed_gate_fixture"
        try:
            if spec.key != "ag01" and formal_objects:
                agent_request = build_linked_demo_agent_request(
                    spec,
                    project_context,
                    context_snapshot,
                    formal_objects,
                    session_id=body.session_id,
                    requested_language=body.requested_language,
                )
                execution_mode = "project_linked"
            else:
                agent_request = build_demo_agent_request(
                    spec,
                    project_context,
                    context_snapshot,
                    session_id=body.session_id,
                    requested_language=body.requested_language,
                )
        except DemoPrerequisiteError as error:
            return {
                "agent_key": spec.key,
                "agent_title": spec.title,
                "template_input": spec.input_summary,
                "expected_outputs": spec.output_summary,
                "execution_mode": "project_linked",
                "call_state": "blocked",
                "failure_category": None,
                "http_status": None,
                "correlation_checks": {},
                "response_status": "blocked",
                "summary_text": "该阶段尚缺少上游已确认项目对象，尚未调用专业 Agent。",
                "artifacts": [],
                "evidence": [],
                "artifact_count": 0,
                "evidence_count": 0,
                "memory_update_count": 0,
                "warning_count": 0,
                "error_count": 1,
                "warnings": [],
                "errors": [
                    {
                        "error_code": ErrorCode.OBJECT_STATUS_NOT_ALLOWED.value,
                        "message": "该阶段所需的上游对象尚未全部确认。",
                        "field": "project_objects",
                        "recoverable": True,
                        "suggested_action": "先确认上游 Agent 生成的项目对象，再继续当前阶段。",
                    }
                ],
                "new_pending_count": 0,
                "pending_update_count": len(repository.list_pending_updates(project_id)),
                "project_version": project_context.project_version,
                "elapsed_ms": None,
                "trace_persisted": False,
                "ai_generated_notice": _AI_GENERATED_NOTICE,
                "missing_collections": list(error.missing_collections),
            }
        client, close_client = request.app.state.demo_agent_client_lease_factory(spec)
        try:
            execution = execute_ag01_request(
                agent_request,
                client=client,
                repository=repository,
                session=session,
                agent_id=spec.agent_id,
            )
            session.commit()
        except Exception:
            session.rollback()
            return _error_response([_safe_demo_execution_failure_error()], status_code=500)
        finally:
            if close_client is not None:
                close_client()

        response = execution.call_result.agent_response
        combined_errors = [*execution.errors]
        if response is not None:
            combined_errors.extend(response.errors)
        refreshed_context = repository.get_project_context(project_id)
        return {
            "agent_key": spec.key,
            "agent_title": spec.title,
            "template_input": spec.input_summary,
            "expected_outputs": spec.output_summary,
            "execution_mode": execution_mode,
            "call_state": execution.call_result.call_state.value,
            "failure_category": (execution.call_result.failure_category.value if execution.call_result.failure_category else None),
            "http_status": execution.call_result.http_status,
            "correlation_checks": execution.call_result.correlation_checks,
            "response_status": response.status.value if response is not None else None,
            "summary_text": response.summary_text if response is not None else None,
            "artifacts": _display_artifacts(response),
            "evidence": _display_evidence(response),
            "artifact_count": len(response.artifacts) if response is not None else 0,
            "evidence_count": len(response.evidence) if response is not None else 0,
            "memory_update_count": len(response.memory_updates) if response is not None else 0,
            "warning_count": len(response.warnings) if response is not None else 0,
            "error_count": len(combined_errors),
            "warnings": [warning.model_dump(mode="json") for warning in (response.warnings if response else [])],
            "errors": _safe_errors(combined_errors),
            "new_pending_count": len(execution.staged_update_ids),
            "pending_update_count": len(repository.list_pending_updates(project_id)),
            "project_version": (
                refreshed_context.project_version if refreshed_context is not None else project_context.project_version
            ),
            "elapsed_ms": _elapsed_ms(execution.trace_record.started_at, execution.trace_record.completed_at),
            "trace_persisted": True,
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

    @router.post("/{project_id}/pending-updates/confirm-batch", response_model=None)
    def confirm_pending_updates_batch(
        project_id: ProjectId,
        body: PendingUpdateBatchDecisionRequest,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Confirm one same-version batch through the ProjectMemory transaction."""
        repository = ProjectMemoryRepository(session)
        if repository.get_project_context(project_id) is None:
            return _error_response([_project_not_found_error()], status_code=404)
        try:
            repository.confirm_pending_updates(
                project_id,
                body.update_ids,
                confirmed_by="local_demo_user",
                confirmation_note=body.processing_note,
            )
            session.commit()
        except Exception as error:
            session.rollback()
            return _pending_update_decision_error_response(error)

        review = repository.get_project_review(project_id)
        if review is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {
            "pending_status": "confirmed",
            "confirmed_count": len(body.update_ids),
            "project_version": review.project_version,
            "version_record": _version_record_summary(review.latest_version_record),
            "review": _project_review_payload(review),
        }

    @router.post("/{project_id}/pending-updates/{update_id}/confirm", response_model=None)
    def confirm_pending_update(
        project_id: ProjectId,
        update_id: str,
        body: PendingUpdateDecisionRequest | None = None,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Commit one existing pending proposal through the proven P2-4 confirmation transaction."""
        repository = ProjectMemoryRepository(session)
        if repository.get_project_context(project_id) is None:
            return _error_response([_project_not_found_error()], status_code=404)
        try:
            decided = repository.confirm_pending_update(
                project_id,
                update_id,
                confirmed_by="local_demo_user",
                confirmation_note=body.processing_note if body is not None else None,
            )
            session.commit()
        except Exception as error:
            session.rollback()
            return _pending_update_decision_error_response(error)

        review = repository.get_project_review(project_id)
        if review is None:  # Defensive only: confirmation requires an existing project.
            return _error_response([_project_not_found_error()], status_code=404)
        return {
            "pending_status": decided.processing_status,
            "project_version": review.project_version,
            "version_record": _version_record_summary(review.latest_version_record),
            "review": _project_review_payload(review),
        }

    @router.post("/{project_id}/pending-updates/{update_id}/reject", response_model=None)
    def reject_pending_update(
        project_id: ProjectId,
        update_id: str,
        body: PendingUpdateDecisionRequest | None = None,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Commit one rejection without modifying formal objects or the project version."""
        repository = ProjectMemoryRepository(session)
        if repository.get_project_context(project_id) is None:
            return _error_response([_project_not_found_error()], status_code=404)
        try:
            decided = repository.reject_pending_update(
                project_id,
                update_id,
                rejected_by="local_demo_user",
                rejection_note=body.processing_note if body is not None else None,
            )
            session.commit()
        except Exception as error:
            session.rollback()
            return _pending_update_decision_error_response(error)

        review = repository.get_project_review(project_id)
        if review is None:  # Defensive only: rejection requires an existing project.
            return _error_response([_project_not_found_error()], status_code=404)
        return {
            "pending_status": decided.processing_status,
            "project_version": review.project_version,
            "review": _project_review_payload(review),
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
        "artifacts": [],
        "evidence": [],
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
        "elapsed_ms": None,
        "trace_persisted": False,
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


def _safe_demo_execution_failure_error() -> ErrorItem:
    """Keep specialist-call exceptions, envelopes, and configuration out of browser output."""
    return ErrorItem(
        error_code=ErrorCode.SUBFLOW_FAILED,
        message="固定 Demo Agent 执行未完成。",
        field=None,
        recoverable=True,
        suggested_action="检查固定 Demo 输入条件后再显式调用。",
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


def _elapsed_ms(started_at: datetime, completed_at: datetime | None) -> int | None:
    """Expose only a coarse duration; timestamps and trace identifiers stay server-side."""
    if completed_at is None:
        return None
    return max(0, round((completed_at - started_at).total_seconds() * 1000))


def _display_artifacts(response) -> list[dict]:
    """Project only public Agent artifacts for a text-only, injection-safe result card."""
    if response is None:
        return []
    return [
        {
            "artifact_type": artifact.artifact_type.value,
            "title": artifact.title,
            "summary": artifact.summary,
            "content": artifact.content,
            "structured_data": artifact.structured_data,
        }
        for artifact in response.artifacts
    ]


def _display_evidence(response) -> list[dict]:
    """Project only public, citation-facing EvidenceItem fields for the AG01 result card."""
    if response is None:
        return []
    return [
        {
            "title": evidence.title,
            "authors": evidence.authors,
            "year": evidence.year,
            "venue_or_publisher": evidence.venue_or_publisher,
            "doi": evidence.doi,
            "url": evidence.url,
            "section": evidence.section,
            "evidence_summary": evidence.evidence_summary,
            "evidence_level": evidence.evidence_level.value,
            "verification_status": evidence.verification_status,
            "access_status": evidence.access_status,
        }
        for evidence in response.evidence
    ]


def _project_review_payload(review) -> dict:
    """Return the existing P2-5 read model without an ORM object or private data."""
    payload = asdict(review)
    if review.latest_version_record is not None:
        payload["latest_version_record"] = review.latest_version_record.model_dump(mode="json")
    return payload


def _version_record_summary(version_record) -> dict | None:
    """Project only the safe, user-visible audit fields of a freshly written VersionRecord."""
    if version_record is None:
        return None
    return {
        "version_record_id": version_record.version_record_id,
        "project_version": version_record.project_version,
        "change_type": version_record.change_type,
        "change_summary": version_record.change_summary,
        "source_agent": version_record.source_agent,
        "confirmation_status": version_record.confirmation_status.value,
        "created_at": version_record.created_at.isoformat(),
    }


def _pending_update_decision_error_response(error: Exception) -> JSONResponse:
    """Map P2 transaction blockers to safe public errors without exposing exception text."""
    if isinstance(error, ProjectNotFoundError):
        return _error_response([_project_not_found_error()], status_code=404)
    if isinstance(error, PendingUpdateNotFoundError):
        return _error_response(
            [
                ErrorItem(
                    error_code=ErrorCode.OBJECT_NOT_FOUND,
                    message="待确认更新不存在或不属于当前项目。",
                    field="update_id",
                    recoverable=True,
                    suggested_action="刷新待确认列表后再处理。",
                )
            ],
            status_code=404,
        )
    if isinstance(error, ProjectVersionConflictError):
        return _error_response([_project_version_conflict_error()], status_code=409)
    if isinstance(error, PendingUpdateDecisionStateError):
        return _error_response(
            [
                ErrorItem(
                    error_code=ErrorCode.OBJECT_STATUS_NOT_ALLOWED,
                    message="该待确认更新已处理，不能再次操作。",
                    field="update_id",
                    recoverable=True,
                    suggested_action="刷新待确认列表。",
                )
            ],
            status_code=409,
        )
    if isinstance(error, UnsupportedMemoryUpdateError):
        return _error_response(
            [
                ErrorItem(
                    error_code=ErrorCode.OUT_OF_SCOPE,
                    message="该建议的操作或目标集合不支持通过当前页面确认。",
                    field="update_id",
                    recoverable=True,
                    suggested_action="保留建议并通过支持的流程处理。",
                )
            ],
            status_code=409,
        )
    if isinstance(error, (TargetObjectMismatchError, DuplicateProjectObjectError)):
        return _error_response(
            [
                ErrorItem(
                    error_code=ErrorCode.INVALID_REQUEST,
                    message="该待确认更新无法安全写入正式项目知识。",
                    field="update_id",
                    recoverable=True,
                    suggested_action="刷新项目后重新检查该建议。",
                )
            ],
            status_code=409,
        )
    return _error_response(
        [
            ErrorItem(
                error_code=ErrorCode.INVALID_REQUEST,
                message="待确认更新处理未完成。",
                field="update_id",
                recoverable=True,
                suggested_action="刷新页面后重试。",
            )
        ],
        status_code=400,
    )
