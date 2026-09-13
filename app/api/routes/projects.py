"""Minimal project lifecycle JSON API for the P5-1 web entry page."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import math
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.api.dependencies import get_database_session
from app.core.ids import generate_file_id
from app.api.auth_dependencies import require_current_user
from app.persistence.models import User, Project
from app.persistence.repositories import (
    DuplicateProjectObjectError,
    ObjectNotFoundError,
    PendingUpdateDecisionStateError,
    PendingUpdateNotFoundError,
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
    TargetObjectMismatchError,
    UnsupportedMemoryUpdateError,
    InvalidContextSelectionError,
)
from app.schemas.common import ErrorItem, FileId, FileRef, ProjectId
from app.schemas.entry import Ag00UserInput
from app.schemas.enums import ErrorCode, PrivacyLevel, TaskType
from app.schemas.project import ProjectProfileUpdate
from app.schemas.router import RouterDecisionStatus, RouterRouteTarget, RoutingInput
from app.services.ag01_execution import execute_ag01_request
from app.services.context_resolution import resolve_project_context
from app.services.demo_agents import (
    DemoPrerequisiteError,
    build_demo_agent_request,
    build_linked_demo_agent_request,
    build_project_linked_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)
from app.services.request_preparation import prepare_ag01_request
from app.services.project_files import (
    MIME_BY_EXTENSION,
    ProjectFileValidationError,
    map_result_rows,
    parse_upload,
    remove_upload,
    store_upload,
    validate_upload,
)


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


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_name: str = Field(default="未命名项目", min_length=1, max_length=512)

    @field_validator("project_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ProjectRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_name: str = Field(min_length=1, max_length=512)

    @field_validator("project_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ResultFileMappingRequest(BaseModel):
    """Explicitly map an uploaded table into AG03 result rows."""

    model_config = ConfigDict(extra="forbid")

    experiment_id_column: str = Field(min_length=1, max_length=256)
    metric_name_column: str = Field(min_length=1, max_length=256)
    value_column: str = Field(min_length=1, max_length=256)
    case_id_column: str | None = Field(default=None, max_length=256)
    method_id_column: str | None = Field(default=None, max_length=256)
    demo_only_column: str | None = Field(default=None, max_length=256)
    sheet_name: str | None = Field(default=None, max_length=256)

    @field_validator(
        "experiment_id_column", "metric_name_column", "value_column", "case_id_column", "method_id_column", "demo_only_column", "sheet_name"
    )
    @classmethod
    def normalize_mapping_value(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized


class DeprecateBatchRequest(BaseModel):
    """P047：批量作废请求——一次调用仅产生一个项目版本。"""

    model_config = ConfigDict(extra="forbid")

    object_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str | None = Field(default=None, max_length=2000)


class ResearchInsightRequest(BaseModel):
    """Page-only input for one explicit research-insight request."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    user_query: str
    requested_language: str = "zh-CN"
    context_refs: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("session_id", "user_query")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-empty string")
        return normalized_value

    @field_validator("context_refs")
    @classmethod
    def normalize_context_refs(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("context_refs must contain unique non-blank values")
        return normalized


class DemoAgentRequest(BaseModel):
    """Page-only control for an explicit fixed AG01--AG04 demo template."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    requested_language: str = "zh-CN"
    context_refs: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("session_id")
    @classmethod
    def require_non_blank_session_id(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-empty string")
        return normalized_value

    @field_validator("context_refs")
    @classmethod
    def normalize_context_refs(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("context_refs must contain unique non-blank values")
        return normalized


class SpecialistAgentRequest(BaseModel):
    """Normal page input for a user-requested project-linked specialist run."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    user_query: str = Field(min_length=1, max_length=20000)
    requested_language: str = "zh-CN"
    context_refs: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("session_id", "user_query")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must be a non-empty string")
        return normalized


class StandaloneAg03ResultRow(BaseModel):
    """One explicitly supplied numeric observation for independent AG03 analysis."""

    model_config = ConfigDict(extra="forbid")

    experiment_id: str = Field(min_length=1, max_length=160)
    metric_name: str = Field(min_length=1, max_length=160)
    value: float
    case_id: str | None = Field(default=None, max_length=160)
    method_id: str | None = Field(default=None, max_length=160)
    demo_only: bool = False

    @field_validator("experiment_id", "metric_name", "case_id", "method_id")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("value")
    @classmethod
    def require_finite_value(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("must be finite")
        return value


class StandaloneAg03Request(BaseModel):
    """Page-only AG03 request with no implicit project-memory dependency."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    user_query: str = Field(min_length=1, max_length=20000)
    structured_results: list[StandaloneAg03ResultRow] = Field(min_length=1, max_length=1000)
    result_file_ids: list[FileId] = Field(default_factory=list, max_length=20)
    analysis_mode: Literal["descriptive", "hypothesis_validation"] | None = None
    hypothesis: str | None = Field(default=None, max_length=4000)
    experiment_description: str | None = Field(default=None, max_length=8000)
    save_to_project: bool = False
    target_project_id: ProjectId | None = None
    chat_id: str | None = Field(default=None, min_length=1, max_length=128)
    requested_language: str = "zh-CN"

    @field_validator("session_id", "user_query", "hypothesis", "experiment_description", "chat_id")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be blank")
        return normalized

    @field_validator("target_project_id")
    @classmethod
    def normalize_target_project_id(cls, value: ProjectId | None) -> ProjectId | None:
        return value

    @model_validator(mode="after")
    def require_consistent_save_choice(self) -> "StandaloneAg03Request":
        if self.save_to_project and self.target_project_id is None:
            raise ValueError("target_project_id is required when save_to_project is true")
        if not self.save_to_project and self.target_project_id is not None:
            raise ValueError("target_project_id requires save_to_project=true")
        if self.result_file_ids and not self.save_to_project:
            raise ValueError("result_file_ids require save_to_project=true")
        if self.analysis_mode == "hypothesis_validation" and not self.hypothesis:
            raise ValueError("hypothesis is required for hypothesis_validation")
        return self

class WorkspaceTaskCreateRequest(BaseModel):
    """Internal page task metadata; it is not a public AgentRequest."""

    model_config = ConfigDict(extra="forbid")

    agent_key: str
    task_prompt: str = Field(min_length=1, max_length=20000)
    context_refs: list[str] = Field(default_factory=list, max_length=100)
    source_task_id: str | None = None

    @field_validator("agent_key")
    @classmethod
    def validate_agent_key(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"ag01", "ag02", "ag03", "ag04"}:
            raise ValueError("unsupported agent_key")
        return value

    @field_validator("task_prompt")
    @classmethod
    def normalize_prompt(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("task_prompt must not be blank")
        return value

    @field_validator("context_refs")
    @classmethod
    def normalize_context_refs(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("context_refs must contain unique non-blank values")
        return normalized


class WorkspaceTaskResultRequest(BaseModel):
    """Safe result projection from a completed page task."""

    model_config = ConfigDict(extra="forbid")

    result: dict[str, object]


class WorkspaceChatMessageRequest(BaseModel):
    """One persisted browser message belonging to an existing workspace Chat."""

    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=120000)
    display_result: dict[str, object] | None = None
    # P027：用户消息随行的附件元数据（仅名称等展示字段），随消息一起持久化，
    # 使附件卡片在终态渲染与历史回放中保持可见。
    attachments: list[dict[str, object]] | None = None

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("content must not be blank")
        return value


class PendingUpdateDisplay(BaseModel):
    """Allow-listed browser projection; it never exposes MemoryUpdate.new_value."""

    model_config = ConfigDict(extra="forbid")

    update_id: str
    target_collection: str
    target_object_id: str
    display_label: str
    display_summary: str | None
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
    router = APIRouter(prefix="/api/projects", tags=["projects"], dependencies=[Depends(require_current_user)])

    @router.get("/", response_model=None)
    def list_projects(request: Request, session: Session = Depends(get_database_session)) -> dict:
        user: User | None = getattr(request.state, "current_user", None)
        repository = ProjectMemoryRepository(session)
        if user is not None:
            return {"projects": repository.list_project_summaries(user.id)}
        # In local development there may be pre-auth projects (owner NULL) as
        # well as projects created by the one local user.  Returning all local
        # project headers keeps the sidebar usable after a service restart.
        # Release mode rejects unauthenticated callers in the dependency.
        projects = session.scalars(select(Project).order_by(Project.updated_at.desc())).all()
        return {"projects": [repository.get_project_summary(project.project_id) for project in projects]}

    @router.post("/", response_model=None)
    def create_project(body: ProjectCreateRequest, request: Request, session: Session = Depends(get_database_session)) -> dict:
        user: User | None = getattr(request.state, "current_user", None)
        repository = ProjectMemoryRepository(session)
        effective_owner_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        context = repository.create_project(
            project_name=body.project_name,
            owner_display_name=user.username if user is not None else "未指定用户",
            owner_user_id=effective_owner_id,
        )
        session.commit()
        return {"project_context": context.model_dump(mode="json")}

    @router.get("/{project_id}/files", response_model=None)
    def list_project_files(project_id: ProjectId, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        project = session.get(Project, project_id)
        user: User | None = getattr(request.state, "current_user", None)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        records = ProjectMemoryRepository(session).list_project_files(project_id)
        return {"files": [_project_file_payload(item) for item in records or []]}

    @router.post("/{project_id}/files", response_model=None)
    async def upload_project_file(
        project_id: ProjectId,
        request: Request,
        file: UploadFile = File(...),
        purpose: str = Form(default="project_material"),
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        project = session.get(Project, project_id)
        user: User | None = getattr(request.state, "current_user", None)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        content = await file.read(request.app.state.settings.max_upload_bytes + 1)
        try:
            original_name, suffix = validate_upload(file.filename or "", content, request.app.state.settings.max_upload_bytes)
            normalized_purpose = purpose.strip()[:128] or "project_material"
            file_id = generate_file_id()
            storage_name, digest = store_upload(
                request.app.state.settings.file_storage_root,
                project_id,
                file_id,
                suffix,
                content,
            )
            parse_status, parsed_json, parse_error = parse_upload(suffix, content)
            record = ProjectMemoryRepository(session).create_project_file(
                file_id=file_id,
                project_id=project_id,
                original_name=original_name,
                storage_name=storage_name,
                mime_type=MIME_BY_EXTENSION[suffix],
                byte_size=len(content),
                sha256=digest,
                purpose=normalized_purpose,
                parse_status=parse_status,
                parse_error=parse_error,
                parsed_json=parsed_json,
            )
            session.commit()
            return {"file": _project_file_payload(record)}
        except ProjectFileValidationError as exc:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "invalid_file", "message": str(exc)})
        except Exception:
            session.rollback()
            if 'storage_name' in locals():
                remove_upload(request.app.state.settings.file_storage_root, project_id, storage_name)
            return JSONResponse(status_code=500, content={"error": "file_upload_failed"})

    @router.post("/{project_id}/files/{file_id}/result-mapping", response_model=None)
    def map_project_file_results(
        project_id: ProjectId,
        file_id: str,
        body: ResultFileMappingRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        project = session.get(Project, project_id)
        user: User | None = getattr(request.state, "current_user", None)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        record = ProjectMemoryRepository(session).get_project_file(project_id, file_id)
        if record is None:
            return JSONResponse(status_code=404, content={"error": "file_not_found"})
        if record.parse_status != "parsed":
            return JSONResponse(status_code=422, content={"error": "file_not_parseable"})
        try:
            rows = map_result_rows(record.parsed_json, body.model_dump(exclude_none=True), body.sheet_name)
        except ProjectFileValidationError as exc:
            return JSONResponse(status_code=422, content={"error": "invalid_result_mapping", "message": str(exc)})
        return {"file_id": record.file_id, "structured_results": rows, "row_count": len(rows)}

    @router.post("/standalone-agent-runs/ag03", response_model=None)
    def run_standalone_ag03(
        body: StandaloneAg03Request,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Run AG03 only from this request's user-provided structured results.

        No-save runs neither persist a trace nor stage MemoryUpdates. Explicit
        project saving is the sole path that enters the established pending
        update confirmation workflow.
        """
        spec = get_demo_agent_spec("ag03")
        if spec is None:
            return _error_response([_safe_specialist_execution_failure_error()], status_code=500)

        repository = ProjectMemoryRepository(session)
        user: User | None = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if body.chat_id is not None and (
            user_id is None or repository.get_chat(body.chat_id, user_id) is None
        ):
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        project_context = None
        if body.save_to_project:
            assert body.target_project_id is not None
            target = session.get(Project, body.target_project_id)
            if target is None or (
                request.app.state.auth_required and (user is None or target.owner_user_id != user.id)
            ):
                return _error_response([_project_not_found_error()], status_code=404)
            project_context = repository.get_project_context(body.target_project_id)
            if project_context is None:
                return _error_response([_project_not_found_error()], status_code=404)

        result_files = []
        if body.result_file_ids:
            assert project_context is not None
            unique_file_ids = list(dict.fromkeys(body.result_file_ids))
            for file_id in unique_file_ids:
                record = repository.get_project_file(project_context.project_id, file_id)
                if record is None:
                    return JSONResponse(status_code=422, content={"error": "invalid_result_file_ref"})
                if record.parse_status != "parsed" or record.mime_type not in {"text/csv", MIME_BY_EXTENSION[".xlsx"]}:
                    return JSONResponse(status_code=422, content={"error": "result_file_not_parseable_table"})
                result_files.append(record)
        result_file_refs, result_file_context = _ag03_uploaded_result_inputs(result_files)

        try:
            agent_request = build_standalone_ag03_request(
                session_id=body.session_id,
                user_query=body.user_query,
                analysis_mode=body.analysis_mode,
                hypothesis=body.hypothesis,
                experiment_description=body.experiment_description,
                structured_results=[row.model_dump(mode="json") for row in body.structured_results],
                project_id=project_context.project_id if project_context is not None else None,
                base_project_version=project_context.project_version if project_context is not None else 1,
                requested_language=body.requested_language,
                input_files=result_file_refs,
                result_file_context=result_file_context,
            )
        except ValueError:
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.INVALID_REQUEST,
                        message="独立结果验证输入不符合要求。",
                        field="structured_results",
                        recoverable=True,
                        suggested_action="补充至少一条包含实验组、指标和有限数值的结构化结果。",
                    )
                ],
                status_code=422,
            )

        client, close_client = request.app.state.demo_agent_client_lease_factory(spec)
        started_at = datetime.now(timezone.utc)
        try:
            if project_context is not None:
                execution = execute_ag01_request(
                    agent_request,
                    client=client,
                    repository=repository,
                    session=session,
                    agent_id=spec.agent_id,
                )
                session.commit()
                response = execution.call_result.agent_response
                combined_errors = [*execution.errors]
                if response is not None:
                    combined_errors.extend(response.errors)
                refreshed = repository.get_project_context(project_context.project_id)
                payload = _standalone_ag03_payload(
                    spec=spec,
                    call_result=execution.call_result,
                    response=response,
                    errors=combined_errors,
                    started_at=execution.trace_record.started_at,
                    completed_at=execution.trace_record.completed_at,
                    save_to_project=True,
                    new_pending_count=len(execution.staged_update_ids),
                    pending_update_count=len(repository.list_pending_updates(project_context.project_id)),
                    project_version=(refreshed.project_version if refreshed is not None else project_context.project_version),
                    trace_persisted=True,
                )
                _persist_standalone_ag03_chat(repository, body, user_id, payload)
                session.commit()
                return payload

            call_result = client.invoke(agent_request)
            response = call_result.agent_response
            # Independent analysis never retains or exposes proposed writes.
            if response is not None:
                response = response.model_copy(update={"memory_updates": []})
            combined_errors = [*call_result.errors]
            if response is not None:
                combined_errors.extend(response.errors)
            payload = _standalone_ag03_payload(
                spec=spec,
                call_result=call_result,
                response=response,
                errors=combined_errors,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                save_to_project=False,
                new_pending_count=0,
                pending_update_count=0,
                project_version=None,
                trace_persisted=False,
            )
            _persist_standalone_ag03_chat(repository, body, user_id, payload)
            session.commit()
            return payload
        except Exception:
            session.rollback()
            return _error_response([_safe_standalone_execution_failure_error()], status_code=500)
        finally:
            if close_client is not None:
                close_client()

    @router.patch("/{project_id}/name", response_model=None)
    def rename_project(
        project_id: ProjectId,
        body: ProjectRenameRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        project = session.get(Project, project_id)
        if project is None or (
            request.app.state.auth_required and (user is None or project.owner_user_id != user.id)
        ):
            return _error_response([_project_not_found_error()], status_code=404)
        project.project_name = body.project_name
        project.project_version = int(project.project_version) + 1
        session.commit()
        return {"project_context": ProjectMemoryRepository(session).get_project_context(project_id).model_dump(mode="json")}

    @router.post("/resolve", response_model=None)
    def resolve_project(
        body: ResolveProjectRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        repository = ProjectMemoryRepository(session)
        user: User | None = getattr(request.state, "current_user", None)
        if request.app.state.auth_required and user is None:
            return _error_response([_authentication_required_error()], status_code=401)
        if body.project_id is not None:
            owned = session.get(Project, body.project_id)
            if request.app.state.auth_required and (owned is None or owned.owner_user_id != user.id):  # type: ignore[union-attr]
                return _error_response([_project_not_found_error()], status_code=404)
        resolved = resolve_project_context(
            Ag00UserInput(
                user_query="网页项目入口",
                project_id=body.project_id,
                session_id=body.session_id,
                input_files=[],
            ),
            repository,
            owner_user_id=user.id if user is not None else None,
            owner_display_name=user.username if user is not None else None,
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

    @router.post("/{project_id}/objects/deprecate-batch", response_model=None)
    def deprecate_project_objects_batch(project_id: ProjectId, body: DeprecateBatchRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        """P047：批量作废——仅写一条 VersionRecord、项目版本仅 +1；已作废项幂等跳过。"""
        user: User | None = getattr(request.state, "current_user", None)
        project = session.get(Project, project_id)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        try:
            result = ProjectMemoryRepository(session).deprecate_objects_batch(
                project_id,
                body.object_ids,
                deprecated_by=user.username if user is not None else "用户",
                reason=body.reason,
            )
        except ObjectNotFoundError as exc:
            session.rollback()
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.OBJECT_NOT_FOUND,
                        message=str(exc),
                        field=None,
                        recoverable=True,
                        suggested_action="刷新 ProjectMemory 后重试。",
                    )
                ],
                status_code=404,
            )
        except ValueError as exc:
            session.rollback()
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.INVALID_REQUEST,
                        message=str(exc),
                        field=None,
                        recoverable=True,
                        suggested_action="刷新页面后重试。",
                    )
                ],
                status_code=422,
            )
        session.commit()
        return result

    @router.post("/{project_id}/objects/{object_id}/deprecate", response_model=None)
    def deprecate_project_object(project_id: ProjectId, object_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        """P017：作废一条已确认知识；重复作废幂等，历史版本保留。"""
        user: User | None = getattr(request.state, "current_user", None)
        project = session.get(Project, project_id)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        try:
            result = ProjectMemoryRepository(session).deprecate_object(
                project_id,
                object_id,
                deprecated_by=user.username if user is not None else "用户",
            )
        except ObjectNotFoundError as exc:
            session.rollback()
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.OBJECT_NOT_FOUND,
                        message=str(exc),
                        field=None,
                        recoverable=True,
                        suggested_action="刷新 ProjectMemory 后重试。",
                    )
                ],
                status_code=404,
            )
        except ValueError as exc:
            session.rollback()
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.INVALID_REQUEST,
                        message=str(exc),
                        field=None,
                        recoverable=True,
                        suggested_action="刷新页面后重试。",
                    )
                ],
                status_code=422,
            )
        session.commit()
        return result

    @router.get("/{project_id}/objects/{object_id}", response_model=None)
    def get_project_object_for_inspection(project_id: ProjectId, object_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        """F3：单对象只读检视（证据溯源面板）。校验归属；未确认/已作废对象同样返回并带状态，由前端给出对应提示。"""
        user: User | None = getattr(request.state, "current_user", None)
        project = session.get(Project, project_id)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        repository = ProjectMemoryRepository(session)
        record = repository.get_object_for_inspection(project_id, object_id)
        if record is None:
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.OBJECT_NOT_FOUND,
                        message=f"未找到对象 {object_id}。",
                        field=None,
                        recoverable=True,
                        suggested_action="确认引用 ID 是否属于当前项目。",
                    )
                ],
                status_code=404,
            )
        collected_objects: set[str] = set()
        collected_files: set[str] = set()
        collected_pages: set[int] = set()
        _collect_reference_ids(record["object_json"], collected_objects, collected_files, collected_pages)
        collected_objects.discard(record["object_id"])
        source_objects: list[dict[str, Any]] = []
        for source_id in sorted(collected_objects)[:20]:
            source = repository.get_object_for_inspection(project_id, source_id)
            if source is not None:
                source_objects.append(
                    {
                        "object_id": source["object_id"],
                        "object_collection": source["object_collection"],
                        "object_type": source["object_type"],
                        "object_status": source["object_status"],
                        "confirmation_status": source["confirmation_status"],
                    }
                )
        files: list[dict[str, Any]] = []
        if collected_files:
            for file_record in repository.list_project_files(project_id) or []:
                if file_record.file_id in collected_files:
                    files.append({"file_id": file_record.file_id, "name": file_record.original_name, "parse_status": file_record.parse_status})
        return {
            "object": record,
            "source_objects": source_objects,
            "files": files,
            "pages": sorted(collected_pages),
        }

    @router.delete("/{project_id}", response_model=None)
    def delete_project(project_id: ProjectId, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request, "state", None) and getattr(request.state, "current_user", None)
        project = session.get(Project, project_id)
        if project is None or (request.app.state.auth_required and (user is None or project.owner_user_id != user.id)):
            return _error_response([_project_not_found_error()], status_code=404)
        from app.persistence.models import AgentTask, AgentTrace, PendingUpdate, ProjectFile, ProjectObject, SessionState
        for model in (AgentTask, AgentTrace, PendingUpdate, ProjectFile, ProjectObject, SessionState):
            session.execute(model.__table__.delete().where(model.project_id == project_id))
        session.delete(project)
        try:
            session.commit()
        except IntegrityError as exc:
            # P003 根因修复：project_files 等关联表为 RESTRICT 外键，删除被拦截时
            # 返回具体错误码而非裸抛 500，前端可透出可定位信息。
            session.rollback()
            reason = type(exc.orig).__name__ if getattr(exc, "orig", None) else "IntegrityError"
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.PROJECT_DELETE_BLOCKED,
                        message=f"删除项目失败：存在关联记录阻止删除（{reason}）。",
                        field=None,
                        recoverable=True,
                        suggested_action="稍后重试；若持续失败请联系管理员核查数据库外键约束。",
                    )
                ],
                status_code=409,
            )
        return {"deleted": True, "project_id": project_id}

    @router.get("/{project_id}/memory-items", response_model=None)
    def list_memory_items(project_id: ProjectId, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        items = ProjectMemoryRepository(session).list_memory_selection_items(project_id, user.id if user else 0)
        if items is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {"project_id": project_id, "items": items}

    @router.get("/{project_id}/version-history", response_model=None)
    def list_version_history(project_id: ProjectId, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        items = ProjectMemoryRepository(session).list_version_history_items(project_id, user.id if user else 0)
        if items is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {"project_id": project_id, "items": items}

    @router.get("/{project_id}/tasks", response_model=None)
    def list_workspace_tasks(project_id: ProjectId, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        tasks = ProjectMemoryRepository(session).list_workspace_tasks(project_id, user.id if user else 0)
        if tasks is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {"project_id": project_id, "tasks": [_workspace_task_payload(task) for task in tasks]}

    @router.post("/{project_id}/tasks", response_model=None)
    def create_workspace_task(project_id: ProjectId, body: WorkspaceTaskCreateRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        effective_user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if effective_user_id is None:
            return _error_response([_authentication_required_error()], status_code=401)
        try:
            task = ProjectMemoryRepository(session).create_workspace_task(project_id, effective_user_id, body.agent_key, body.task_prompt, body.context_refs, body.source_task_id)
            session.commit()
        except ProjectNotFoundError:
            session.rollback()
            return _error_response([_project_not_found_error()], status_code=404)
        except ValueError as exc:
            session.rollback()
            return _error_response([ErrorItem(error_code=ErrorCode.INVALID_REQUEST, message=str(exc), field=None, recoverable=True, suggested_action="检查任务 Agent、来源任务和上下文选择。")], status_code=422)
        return {"task": _workspace_task_payload(task)}

    @router.patch("/{project_id}/tasks/{task_id}/result", response_model=None)
    def update_workspace_task_result(project_id: ProjectId, task_id: str, body: WorkspaceTaskResultRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        task = ProjectMemoryRepository(session).update_workspace_task_result(task_id, project_id, user.id if user else -1, body.result)
        if task is None:
            return _error_response([_project_not_found_error()], status_code=404)
        session.commit()
        return {"task": _workspace_task_payload(task)}

    @router.get("/{project_id}/tasks/{task_id}/messages", response_model=None)
    def list_workspace_chat_messages(project_id: ProjectId, task_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        messages = ProjectMemoryRepository(session).list_workspace_chat_messages(task_id, project_id, user.id if user else -1)
        if messages is None:
            return _error_response([_project_not_found_error()], status_code=404)
        return {"task_id": task_id, "messages": messages}

    @router.post("/{project_id}/tasks/{task_id}/messages", response_model=None)
    def append_workspace_chat_message(project_id: ProjectId, task_id: str, body: WorkspaceChatMessageRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        messages = ProjectMemoryRepository(session).append_workspace_chat_message(
            task_id,
            project_id,
            user.id if user else -1,
            body.role,
            body.content,
            body.display_result,
            body.attachments,
        )
        if messages is None:
            session.rollback()
            return _error_response([_project_not_found_error()], status_code=404)
        session.commit()
        return {"task_id": task_id, "messages": messages}

    @router.delete("/{project_id}/tasks/{task_id}", response_model=None)
    def delete_workspace_task(project_id: ProjectId, task_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user: User | None = getattr(request.state, "current_user", None)
        from app.persistence.models import AgentTask
        task = session.scalar(select(AgentTask).where(AgentTask.task_id == task_id, AgentTask.project_id == project_id, AgentTask.user_id == (user.id if user else 0)))
        if task is None:
            return _error_response([_project_not_found_error()], status_code=404)
        session.delete(task)
        session.commit()
        return {"deleted": True, "task_id": task_id}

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
        try:
            context_snapshot = repository.get_context_snapshot(project_id, body.context_refs)
        except InvalidContextSelectionError as exc:
            return _error_response([ErrorItem(error_code=ErrorCode.INVALID_REQUEST, message=str(exc), field="context_refs", recoverable=True, suggested_action="仅选择当前项目中已确认的 ProjectMemory 对象。")], status_code=422)
        if project_context is None or context_snapshot is None:
            return _error_response([_project_not_found_error()], status_code=404)

        project_files = repository.list_project_files(project_id) or []
        uploaded_file_refs, uploaded_file_context = _ag01_uploaded_pdf_inputs(project_files)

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
                input_files=uploaded_file_refs,
                requested_language=body.requested_language,
            ),
            project_context,
            context_snapshot,
            router_decision,
            uploaded_file_context=uploaded_file_context,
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
        try:
            context_snapshot = repository.get_context_snapshot(project_id, body.context_refs)
        except InvalidContextSelectionError as exc:
            return _error_response([ErrorItem(error_code=ErrorCode.INVALID_REQUEST, message=str(exc), field="context_refs", recoverable=True, suggested_action="仅选择当前项目中已确认的 ProjectMemory 对象。")], status_code=422)
        if project_context is None or context_snapshot is None:
            return _error_response([_project_not_found_error()], status_code=404)

        try:
            formal_objects = (
                repository.get_objects_by_refs(project_id, [ref for ref in body.context_refs if not ref.startswith("project-")])
                if body.context_refs else repository.get_objects(project_id) or []
            )
        except InvalidContextSelectionError as exc:
            return _error_response([ErrorItem(error_code=ErrorCode.INVALID_REQUEST, message=str(exc), field="context_refs", recoverable=True, suggested_action="仅选择当前项目中已确认的 ProjectMemory 对象。")], status_code=422)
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

    @router.post("/{project_id}/agent-runs/{agent_key}", response_model=None)
    def run_project_linked_specialist(
        project_id: ProjectId,
        agent_key: str,
        body: SpecialistAgentRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        """Run AG02--AG04 from normal user input and confirmed ProjectMemory objects."""
        spec = get_demo_agent_spec(agent_key)
        if spec is None or spec.key == "ag01":
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.UNSUPPORTED_TASK_TYPE,
                        message="The requested specialist route is unavailable.",
                        field="agent_key",
                        recoverable=True,
                        suggested_action="Use research-insight for AG01 or select AG02, AG03, or AG04.",
                    )
                ],
                status_code=404,
            )

        repository = ProjectMemoryRepository(session)
        project_context = repository.get_project_context(project_id)
        try:
            context_snapshot = repository.get_context_snapshot(project_id, body.context_refs)
            formal_objects = (
                repository.get_objects_by_refs(
                    project_id,
                    [ref for ref in body.context_refs if not ref.startswith("project-")],
                )
                if body.context_refs
                else repository.get_objects(project_id) or []
            )
        except InvalidContextSelectionError as exc:
            return _error_response(
                [
                    ErrorItem(
                        error_code=ErrorCode.INVALID_REQUEST,
                        message=str(exc),
                        field="context_refs",
                        recoverable=True,
                        suggested_action="仅选择当前项目中已确认的 ProjectMemory 对象。",
                    )
                ],
                status_code=422,
            )
        if project_context is None or context_snapshot is None:
            return _error_response([_project_not_found_error()], status_code=404)

        try:
            agent_request = build_project_linked_agent_request(
                spec,
                project_context,
                context_snapshot,
                formal_objects,
                user_query=body.user_query,
                session_id=body.session_id,
                requested_language=body.requested_language,
            )
        except DemoPrerequisiteError as error:
            return _specialist_blocked_payload(
                spec,
                body.user_query,
                error,
                repository,
                project_id,
                project_context.project_version,
            )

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
            return _error_response([_safe_specialist_execution_failure_error()], status_code=500)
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
            "user_query": body.user_query,
            "execution_mode": "project_linked",
            "call_state": execution.call_result.call_state.value,
            "failure_category": (
                execution.call_result.failure_category.value
                if execution.call_result.failure_category
                else None
            ),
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
            "warnings": [
                warning.model_dump(mode="json") for warning in (response.warnings if response else [])
            ],
            "errors": _safe_errors(combined_errors),
            "new_pending_count": len(execution.staged_update_ids),
            "pending_update_count": len(repository.list_pending_updates(project_id)),
            "project_version": (
                refreshed_context.project_version
                if refreshed_context is not None
                else project_context.project_version
            ),
            "elapsed_ms": _elapsed_ms(
                execution.trace_record.started_at,
                execution.trace_record.completed_at,
            ),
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
                    target_object_id=record.memory_update.target_object_id,
                    display_label=_pending_update_display_label(record.memory_update),
                    display_summary=_pending_update_display_summary(record.memory_update),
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


def _authentication_required_error() -> ErrorItem:
    return ErrorItem(
        error_code="E401_AUTHENTICATION_REQUIRED",
        message="请先登录后再访问项目。",
        field=None,
        recoverable=True,
        suggested_action="登录后重试。",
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


def _persist_standalone_ag03_chat(
    repository: ProjectMemoryRepository,
    body: StandaloneAg03Request,
    user_id: int | None,
    payload: dict,
) -> None:
    """Persist only visible Chat history, never standalone Agent traces or memory."""
    if body.chat_id is None or user_id is None:
        return
    repository.append_chat_message(
        body.chat_id,
        user_id,
        role="user",
        content=body.user_query,
        source_type="user",
    )
    summary = str(payload.get("summary_text") or "AG03 独立结果验证未完成，请检查输入或调用状态。")
    repository.append_chat_message(
        body.chat_id,
        user_id,
        role="assistant",
        content=summary,
        source_type="ag03",
        display_result=payload,
    )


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


def _safe_specialist_execution_failure_error() -> ErrorItem:
    """Keep normal specialist exceptions and vendor details out of browser output."""
    return ErrorItem(
        error_code=ErrorCode.SUBFLOW_FAILED,
        message="专业 Agent 执行未完成。",
        field=None,
        recoverable=True,
        suggested_action="检查项目中已确认的前置资料后再提交。",
    )


def _safe_standalone_execution_failure_error() -> ErrorItem:
    """Keep independent-run exceptions and provider details out of the browser."""
    return ErrorItem(
        error_code=ErrorCode.SUBFLOW_FAILED,
        message="AG03 独立结果验证未完成。",
        field=None,
        recoverable=True,
        suggested_action="检查结构化结果后再显式提交。",
    )


def _standalone_ag03_payload(
    *,
    spec,
    call_result,
    response,
    errors: list[ErrorItem] | tuple[ErrorItem, ...],
    started_at: datetime,
    completed_at: datetime,
    save_to_project: bool,
    new_pending_count: int,
    pending_update_count: int,
    project_version: int | None,
    trace_persisted: bool,
) -> dict:
    """Return a browser-safe projection without request data or vendor envelopes."""
    return {
        "agent_key": spec.key,
        "agent_title": "AG03 独立验证",
        "execution_mode": "standalone_result_validation",
        "save_to_project": save_to_project,
        "call_state": call_result.call_state.value,
        "failure_category": (
            call_result.failure_category.value if call_result.failure_category else None
        ),
        "http_status": call_result.http_status,
        "correlation_checks": call_result.correlation_checks,
        "response_status": response.status.value if response is not None else None,
        "summary_text": response.summary_text if response is not None else None,
        "artifacts": _display_artifacts(response),
        "evidence": _display_evidence(response),
        "artifact_count": len(response.artifacts) if response is not None else 0,
        "evidence_count": len(response.evidence) if response is not None else 0,
        "memory_update_count": len(response.memory_updates) if response is not None else 0,
        "warning_count": len(response.warnings) if response is not None else 0,
        "error_count": len(errors),
        "warnings": [warning.model_dump(mode="json") for warning in (response.warnings if response else [])],
        "errors": _safe_errors(errors),
        "new_pending_count": new_pending_count,
        "pending_update_count": pending_update_count,
        "project_version": project_version,
        "elapsed_ms": _elapsed_ms(started_at, completed_at),
        "trace_persisted": trace_persisted,
        "ai_generated_notice": _AI_GENERATED_NOTICE,
    }


def _specialist_blocked_payload(
    spec,
    user_query: str,
    error: DemoPrerequisiteError,
    repository: ProjectMemoryRepository,
    project_id: str,
    project_version: int,
) -> dict:
    """Return a safe pre-call block for a normal project-linked specialist request."""
    return {
        "agent_key": spec.key,
        "agent_title": spec.title,
        "user_query": user_query,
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
        "project_version": project_version,
        "elapsed_ms": None,
        "trace_persisted": False,
        "ai_generated_notice": _AI_GENERATED_NOTICE,
        "missing_collections": list(error.missing_collections),
    }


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
            "evidence_id": evidence.evidence_id,
            "source_id": evidence.source_id,
            "title": evidence.title,
            "authors": evidence.authors,
            "year": evidence.year,
            "venue_or_publisher": evidence.venue_or_publisher,
            "doi": evidence.doi,
            "url": evidence.url,
            "file_id": evidence.file_id,
            "section": evidence.section,
            "page": evidence.page,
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


def _workspace_task_payload(task) -> dict:
    return {
        "task_id": task.task_id,
        "project_id": task.project_id,
        "agent_key": task.agent_key,
        "task_prompt": task.task_prompt,
        "context_refs": task.context_refs,
        "source_task_id": task.source_task_id,
        "status": task.status,
        "result_summary": task.result_summary,
        "result": task.result,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }


def _pending_update_display_label(memory_update) -> str:
    """Return one short user-facing label from a public proposed object."""
    value = memory_update.new_value
    label_by_collection = {
        "research_questions": "研究问题",
        "candidate_innovations": "候选创新",
        "evidence": "文献证据",
        "claims": "研究主张",
        "hypotheses": "研究假设",
        "experiment_plans": "实验方案",
        "evaluation_metrics": "评价指标",
        "results": "实验结果",
        "conclusions": "研究结论",
        "academic_materials": "学术材料",
    }
    for field in ("title", "name", "metric_name"):
        candidate = value.get(field)
        if isinstance(candidate, str) and candidate.strip():
            return _display_text(candidate, 120)
    return label_by_collection.get(memory_update.target_collection, memory_update.target_collection)


def _pending_update_display_summary(memory_update) -> str | None:
    """Expose a bounded, purpose-specific preview without returning object JSON."""
    value = memory_update.new_value
    fields_by_collection = {
        "research_questions": ("question", "scope", "motivation"),
        "candidate_innovations": ("proposed_idea", "existing_gap", "expected_contribution"),
        "evidence": ("evidence_summary",),
        "claims": ("claim_text", "statement", "claim"),
        "hypotheses": ("statement", "hypothesis"),
        "experiment_plans": ("objective", "summary", "plan_summary"),
        "evaluation_metrics": ("definition", "description"),
        "results": ("result_summary", "summary"),
        "conclusions": ("conclusion_text", "statement", "summary"),
        "academic_materials": ("summary",),
    }
    for field in fields_by_collection.get(memory_update.target_collection, ("summary", "description")):
        candidate = value.get(field)
        if isinstance(candidate, str) and candidate.strip():
            return _display_text(candidate, 320)
    return None


def _display_text(value: str, limit: int) -> str:
    normalized = " ".join(value.split())
    return normalized if len(normalized) <= limit else normalized[: limit - 1].rstrip() + "…"


def _project_file_payload(record) -> dict:
    """Expose parser metadata and previews, never the server storage path."""
    return {
        "file_id": record.file_id,
        "file_name": record.original_name,
        "mime_type": record.mime_type,
        "byte_size": record.byte_size,
        "sha256": record.sha256,
        "purpose": record.purpose,
        "parse_status": record.parse_status,
        "parse_error": record.parse_error,
        "parsed": record.parsed_json,
        "uploaded_at": record.uploaded_at.isoformat(),
    }


def _collect_reference_ids(value: Any, objects: set[str], files: set[str], pages: set[int], depth: int = 0) -> None:
    """F3：Recursively collect OBJ-*/FILE-* references and evidence page numbers from one object body."""
    if depth > 6:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "page" and isinstance(item, int):
                pages.add(item)
            _collect_reference_ids(item, objects, files, pages, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _collect_reference_ids(item, objects, files, pages, depth + 1)
    elif isinstance(value, str):
        if value.startswith("OBJ-") and len(value) <= 64:
            objects.add(value)
        elif value.startswith("FILE-") and len(value) <= 64:
            files.add(value)


def _ag01_uploaded_pdf_inputs(records) -> tuple[list[FileRef], list[dict]]:
    """Convert project-owned, parsed PDFs into AG01's safe upload contract.

    The workflow receives a durable ``project-file:FILE-*`` reference plus a
    bounded server-side parse projection.  It never receives bytes, browser file
    paths, storage names, or unparsed table data.
    """
    file_refs: list[FileRef] = []
    file_context: list[dict] = []
    for record in records:
        if record.mime_type != "application/pdf" or record.parse_status != "parsed":
            continue
        parsed = record.parsed_json if isinstance(record.parsed_json, dict) else {}
        if parsed.get("kind") != "pdf":
            continue
        excerpts = parsed.get("excerpts")
        bounded_excerpts = []
        if isinstance(excerpts, list):
            for excerpt in excerpts[:3]:
                if not isinstance(excerpt, dict):
                    continue
                page = excerpt.get("page")
                text = excerpt.get("text")
                if not isinstance(page, int) or not isinstance(text, str) or not text.strip():
                    continue
                bounded_excerpts.append({"page": page, "text": text[:12000]})
        safe_parsed = {
            "kind": "pdf",
            "page_count": parsed.get("page_count"),
            "excerpts": bounded_excerpts,
            "truncated": bool(parsed.get("truncated")) or len(bounded_excerpts) < len(excerpts or []),
        }
        file_refs.append(
            FileRef(
                file_id=record.file_id,
                file_name=record.original_name,
                mime_type=record.mime_type,
                file_url=f"project-file:{record.file_id}",
                source_type="project_upload",
                privacy_level=PrivacyLevel.INTERNAL,
                purpose=record.purpose,
                uploaded_at=record.uploaded_at,
                metadata={
                    "parse_status": record.parse_status,
                    "sha256": record.sha256,
                    "byte_size": record.byte_size,
                },
            )
        )
        file_context.append(
            {
                "file_id": record.file_id,
                "parse_status": record.parse_status,
                "parsed": safe_parsed,
            }
        )
    return file_refs, file_context


def _ag03_uploaded_result_inputs(records) -> tuple[list[FileRef], list[dict]]:
    """Project parsed result tables into AG03's file provenance contract."""
    file_refs: list[FileRef] = []
    file_context: list[dict] = []
    for record in records:
        parsed = record.parsed_json if isinstance(record.parsed_json, dict) else {}
        tables = parsed.get("tables")
        if not isinstance(tables, list):
            continue
        safe_tables: list[dict] = []
        for table in tables[:20]:
            if not isinstance(table, dict):
                continue
            safe_tables.append(
                {
                    "sheet_name": table.get("sheet_name"),
                    "columns": table.get("columns", [])[:40],
                    "row_count": table.get("row_count"),
                    "rows": table.get("rows", [])[:50],
                    "truncated": bool(table.get("truncated")),
                }
            )
        file_refs.append(
            FileRef(
                file_id=record.file_id,
                file_name=record.original_name,
                mime_type=record.mime_type,
                file_url=f"project-file:{record.file_id}",
                source_type="project_upload",
                privacy_level=PrivacyLevel.INTERNAL,
                purpose=record.purpose,
                uploaded_at=record.uploaded_at,
                metadata={
                    "parse_status": record.parse_status,
                    "sha256": record.sha256,
                    "byte_size": record.byte_size,
                },
            )
        )
        file_context.append(
            {
                "file_id": record.file_id,
                "parse_status": record.parse_status,
                "parsed": {"kind": "table", "tables": safe_tables},
            }
        )
    return file_refs, file_context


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
