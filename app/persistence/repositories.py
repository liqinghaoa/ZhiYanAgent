"""Synchronous ProjectMemory project lifecycle repository without business services."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ids import generate_project_id, generate_version_record_id
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject, SessionState, utc_now
from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem, MemoryUpdate
from app.schemas.enums import ProjectStage
from app.schemas.project import (
    EvidenceGraph,
    ProjectContextSnapshot,
    ProjectProfileUpdate,
    ProjectPrivacy,
    ResearchProjectContext,
    SelectedObjectRefs,
    VersionRecord,
)


DEFAULT_PRIVACY = {
    "contains_sensitive_data": False,
    "deidentification_confirmed": True,
    "blocked_fields": [],
}


class ProjectNotFoundError(LookupError):
    """Raised when a ProjectMemory operation requires an existing project."""


class ProjectVersionConflictError(ValueError):
    """Raised when a MemoryUpdate was created against a different project version."""


class DuplicatePendingUpdateError(ValueError):
    """Raised when staging would duplicate an existing or in-batch update ID."""


class PendingUpdateNotFoundError(LookupError):
    """Raised when a pending update does not belong to the requested project."""


class PendingUpdateDecisionStateError(ValueError):
    """Raised when an already decided update is submitted for another decision."""


class UnsupportedMemoryUpdateError(ValueError):
    """Raised for operations or target collections outside this single-append scope."""


class TargetObjectMismatchError(ValueError):
    """Raised when target_object_id differs from the required ID inside new_value."""


class DuplicateProjectObjectError(ValueError):
    """Raised when confirmation would overwrite an existing formal project object."""


@dataclass(frozen=True)
class PendingUpdateRecord:
    """Internal read DTO for a pending update; not a public transport contract."""

    update_id: str
    project_id: str
    base_project_version: int
    request_id: str | None
    trace_id: str | None
    source_agent: str
    memory_update: MemoryUpdate
    processing_status: str
    processed_at: datetime | None
    processed_by: str | None
    processing_note: str | None
    created_at: datetime


@dataclass(frozen=True)
class AgentTraceRecord:
    """Detached, sanitized audit record written only by AG00 orchestration."""

    trace_id: str
    project_id: str | None
    request_id: str | None
    response_id: str | None
    agent_id: str
    agent_version: str | None
    task_type: str | None
    call_status: str
    request_json: dict[str, Any] | None
    response_json: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class FormalProjectObject:
    """Internal, detached representation of one stored formal project object."""

    object_id: str
    object_collection: str
    object_type: str
    object_status: str
    confirmation_status: str
    object_version: int
    content_nature: str | None
    source_agent: str | None
    source_agent_version: str | None
    schema_version: str
    created_at: datetime
    updated_at: datetime
    object_json: dict[str, Any]


@dataclass(frozen=True)
class ProjectReview:
    """Internal read-only project review derived solely from persisted records."""

    project_id: str
    project_version: int
    project_stage: str
    project_status: str
    project_name: str
    research_topic: str | None
    updated_at: datetime
    formal_object_count: int
    object_counts_by_collection: dict[str, int]
    object_counts_by_object_status: dict[str, int]
    object_counts_by_confirmation_status: dict[str, int]
    pending_update_count: int
    latest_version_record: VersionRecord | None


@dataclass(frozen=True)
class ProjectProfileUpdateResult:
    """Internal outcome distinguishing an applied profile change from a version-preserving no-op."""

    project_context: ResearchProjectContext
    applied: bool
    changed_fields: tuple[str, ...]
    version_record: VersionRecord | None


class ProjectMemoryRepository:
    """Operate only on projects; transaction completion remains the caller's decision."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_project(
        self,
        *,
        project_name: str,
        owner_display_name: str,
        research_domain: list[str] | None = None,
        project_stage: ProjectStage | str = ProjectStage.NEW,
        research_topic: str | None = None,
        research_background: str | None = None,
        research_objective: str | None = None,
        research_constraints: list[str] | None = None,
        privacy: dict[str, Any] | None = None,
        project_id: str | None = None,
    ) -> ResearchProjectContext:
        """Add a new project row and flush it without committing the Session."""
        normalized_stage = ProjectStage(project_stage).value
        project = Project(
            project_id=project_id or generate_project_id(),
            project_version=1,
            project_name=project_name,
            owner_display_name=owner_display_name,
            research_domain_json=list(research_domain or []),
            project_stage=normalized_stage,
            project_status="active",
            research_topic=research_topic,
            research_background=research_background,
            research_objective=research_objective,
            research_constraints_json=list(research_constraints or []),
            privacy_json={**DEFAULT_PRIVACY, **(privacy or {})},
        )
        self._session.add(project)
        self._session.flush()
        return self._to_context(project)

    def get_project_context(self, project_id: str) -> ResearchProjectContext | None:
        """Return the full section-15 context with no project-object reads in P2-2."""
        project = self._session.get(Project, project_id)
        return self._to_context(project) if project is not None else None

    def get_project_summary(self, project_id: str) -> dict[str, str | int | None] | None:
        """Return only the safe project header needed for listings or selection."""
        project = self._session.get(Project, project_id)
        if project is None:
            return None
        return {
            "project_id": project.project_id,
            "project_version": project.project_version,
            "project_stage": project.project_stage,
            "project_status": project.project_status,
            "project_name": project.project_name,
            "research_topic": project.research_topic,
            "updated_at": project.updated_at.isoformat(),
        }

    def get_context_snapshot(self, project_id: str) -> ProjectContextSnapshot | None:
        """Return the fixed empty-object snapshot without querying project_objects."""
        project = self._session.get(Project, project_id)
        if project is None:
            return None
        return ProjectContextSnapshot(
            project_id=project.project_id,
            project_version=project.project_version,
            project_stage=project.project_stage,
            research_topic=project.research_topic,
            research_background_summary=project.research_background,
            selected_object_refs=SelectedObjectRefs(),
            relevant_objects={},
            known_constraints=project.research_constraints_json,
            pending_confirmations=[],
        )

    def update_project_profile(
        self, project_id: str, profile_update: ProjectProfileUpdate
    ) -> ProjectProfileUpdateResult:
        """Apply a user-confirmed project-header update with strict optimistic version auditing."""
        if not isinstance(profile_update, ProjectProfileUpdate):
            raise TypeError("update_project_profile accepts only validated ProjectProfileUpdate objects.")
        project = self._require_project(project_id)
        if profile_update.base_project_version != project.project_version:
            raise ProjectVersionConflictError(
                "ProjectProfileUpdate base_project_version does not match the current project version."
            )

        attribute_mapping = {
            "research_topic": "research_topic",
            "research_background": "research_background",
            "research_objective": "research_objective",
            "research_constraints": "research_constraints_json",
        }
        changed_fields: list[str] = []
        for field_name in profile_update.provided_fields:
            attribute_name = attribute_mapping[field_name]
            new_value = getattr(profile_update, field_name)
            if getattr(project, attribute_name) != new_value:
                setattr(project, attribute_name, new_value)
                changed_fields.append(field_name)

        if not changed_fields:
            return ProjectProfileUpdateResult(
                project_context=self._to_context(project),
                applied=False,
                changed_fields=(),
                version_record=None,
            )

        updated_at = utc_now()
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        version_record = VersionRecord(
            version_record_id=generate_version_record_id(),
            project_version=next_project_version,
            previous_project_version=previous_project_version,
            change_type="update_project_profile",
            changed_object_ids=[],
            change_summary="更新项目研究信息字段：" + ", ".join(changed_fields),
            change_reason="用户通过 AG00 补充项目基本研究信息",
            changed_by="AG00_Zhiyan_Main",
            source_agent="AG00_Zhiyan_Main",
            confirmation_status="user_confirmed",
            created_at=updated_at,
        )
        project.project_version = next_project_version
        project.updated_at = updated_at
        self._session.add(
            ProjectObject(
                object_id=version_record.version_record_id,
                project_id=project_id,
                object_collection="version_history",
                object_type="VersionRecord",
                object_status="user_confirmed",
                confirmation_status="user_confirmed",
                content_nature=None,
                source_agent="AG00_Zhiyan_Main",
                source_agent_version=None,
                schema_version="1.0.0",
                object_version=1,
                object_json=version_record.model_dump(mode="json"),
                created_at=updated_at,
                updated_at=updated_at,
            )
        )
        self._session.flush()
        return ProjectProfileUpdateResult(
            project_context=self._to_context(project),
            applied=True,
            changed_fields=tuple(changed_fields),
            version_record=version_record,
        )

    def stage_memory_updates(
        self,
        project_id: str,
        memory_updates: Sequence[MemoryUpdate],
        request_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[PendingUpdateRecord]:
        """Atomically flush validated update proposals as internal pending records only."""
        project = self._session.get(Project, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project does not exist: {project_id}")

        updates = list(memory_updates)
        invalid_update = next((update for update in updates if not isinstance(update, MemoryUpdate)), None)
        if invalid_update is not None:
            raise TypeError("stage_memory_updates accepts only validated MemoryUpdate objects.")

        mismatched_update = next(
            (
                update
                for update in updates
                if update.base_project_version != project.project_version
            ),
            None,
        )
        if mismatched_update is not None:
            raise ProjectVersionConflictError(
                "MemoryUpdate base_project_version does not match the current project version."
            )

        update_ids = [update.update_id for update in updates]
        if len(update_ids) != len(set(update_ids)):
            raise DuplicatePendingUpdateError("The staging batch contains duplicate update IDs.")

        if update_ids:
            existing_update_id = self._session.scalar(
                select(PendingUpdate.update_id).where(PendingUpdate.update_id.in_(update_ids))
            )
            if existing_update_id is not None:
                raise DuplicatePendingUpdateError("A pending update with this update ID already exists.")

        pending_records = [
            PendingUpdate(
                update_id=update.update_id,
                project_id=project_id,
                base_project_version=update.base_project_version,
                request_id=request_id,
                trace_id=trace_id,
                source_agent=update.source_agent,
                memory_update_json=update.model_dump(mode="json"),
                processing_status="pending",
                processed_at=None,
                processed_by=None,
                processing_note=None,
                created_at=update.created_at,
            )
            for update in updates
        ]
        self._session.add_all(pending_records)
        self._session.flush()
        return [self._to_pending_update_record(record) for record in pending_records]

    def record_agent_trace(
        self,
        *,
        agent_request: AgentRequest,
        agent_id: str,
        call_status: str,
        agent_response: AgentResponse | None,
        errors: Sequence[ErrorItem],
        started_at: datetime,
        completed_at: datetime,
    ) -> AgentTraceRecord:
        """Persist a public-contract trace without vendor envelopes or runtime secrets."""
        if not isinstance(agent_request, AgentRequest):
            raise TypeError("record_agent_trace accepts only validated AgentRequest objects.")
        if agent_response is not None and not isinstance(agent_response, AgentResponse):
            raise TypeError("agent_response must be a validated AgentResponse object or None.")

        error_codes = [
            error.error_code.value if hasattr(error.error_code, "value") else str(error.error_code)
            for error in errors
        ]
        failure_summary = (
            json.dumps(
                {"call_status": call_status, "error_codes": error_codes},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if error_codes
            else None
        )
        trace = AgentTrace(
            trace_id=agent_request.trace_id,
            project_id=agent_request.project_id,
            request_id=agent_request.request_id,
            response_id=agent_response.response_id if agent_response is not None else None,
            agent_id=agent_response.agent_id if agent_response is not None else agent_id,
            agent_version=agent_response.agent_version if agent_response is not None else None,
            task_type=agent_request.task_type.value,
            call_status=call_status,
            request_json=agent_request.model_dump(mode="json"),
            response_json=(agent_response.model_dump(mode="json") if agent_response is not None else None),
            error_code=error_codes[0] if error_codes else None,
            error_message=failure_summary,
            started_at=started_at,
            completed_at=completed_at,
            created_at=completed_at,
        )
        self._session.add(trace)
        self._session.flush()
        return self._to_agent_trace_record(trace)

    def list_pending_updates(self, project_id: str) -> list[PendingUpdateRecord]:
        """List one project's pending records in deterministic creation/update-ID order."""
        statement = (
            select(PendingUpdate)
            .where(
                PendingUpdate.project_id == project_id,
                PendingUpdate.processing_status == "pending",
            )
            .order_by(PendingUpdate.created_at.asc(), PendingUpdate.update_id.asc())
        )
        return [self._to_pending_update_record(record) for record in self._session.scalars(statement)]

    def get_pending_update(self, project_id: str, update_id: str) -> PendingUpdateRecord | None:
        """Read one pending update only when it belongs to the requested project."""
        statement = select(PendingUpdate).where(
            PendingUpdate.project_id == project_id,
            PendingUpdate.update_id == update_id,
        )
        record = self._session.scalar(statement)
        return self._to_pending_update_record(record) if record is not None else None

    def get_session_project_id(self, session_id: str) -> str | None:
        """Read only the project currently bound to a session, without changing activity data."""
        session_state = self._session.get(SessionState, session_id)
        return session_state.project_id if session_state is not None else None

    def bind_session_to_project(self, session_id: str, project_id: str) -> None:
        """Create or update a minimal session binding while preserving its non-sensitive state JSON."""
        self._require_project(project_id)
        now = utc_now()
        session_state = self._session.get(SessionState, session_id)
        if session_state is None:
            session_state = SessionState(
                session_id=session_id,
                project_id=project_id,
                state_json={},
                created_at=now,
                updated_at=now,
                last_active_at=now,
            )
            self._session.add(session_state)
        else:
            session_state.project_id = project_id
            session_state.updated_at = now
            session_state.last_active_at = now
        self._session.flush()

    def get_objects(
        self,
        project_id: str,
        object_collection: str | None = None,
        object_status: str | None = None,
        confirmation_status: str | None = None,
        include_version_history: bool = False,
    ) -> list[FormalProjectObject] | None:
        """Read detached formal objects with exact filters and deterministic ordering only."""
        with self._session.no_autoflush:
            if self._session.get(Project, project_id) is None:
                return None

            statement = select(ProjectObject).where(ProjectObject.project_id == project_id)
            if not include_version_history:
                statement = statement.where(ProjectObject.object_collection != "version_history")
            if object_collection is not None:
                statement = statement.where(ProjectObject.object_collection == object_collection)
            if object_status is not None:
                statement = statement.where(ProjectObject.object_status == object_status)
            if confirmation_status is not None:
                statement = statement.where(ProjectObject.confirmation_status == confirmation_status)
            statement = statement.order_by(ProjectObject.created_at.asc(), ProjectObject.object_id.asc())
            return [self._to_formal_project_object(record) for record in self._session.scalars(statement)]

    def get_project_review(self, project_id: str) -> ProjectReview | None:
        """Read a factual project review without emitting writes or inferred narrative."""
        with self._session.no_autoflush:
            project = self._session.get(Project, project_id)
            if project is None:
                return None

            formal_object_filter = (
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection != "version_history",
            )
            formal_object_count = self._session.scalar(
                select(func.count()).select_from(ProjectObject).where(*formal_object_filter)
            )
            counts_by_collection = self._grouped_object_counts(project_id, ProjectObject.object_collection)
            counts_by_status = self._grouped_object_counts(project_id, ProjectObject.object_status)
            counts_by_confirmation = self._grouped_object_counts(project_id, ProjectObject.confirmation_status)
            pending_update_count = self._session.scalar(
                select(func.count()).select_from(PendingUpdate).where(
                    PendingUpdate.project_id == project_id,
                    PendingUpdate.processing_status == "pending",
                )
            )
            latest_record = self._session.scalar(
                select(ProjectObject)
                .where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_collection == "version_history",
                )
                .order_by(ProjectObject.created_at.desc(), ProjectObject.object_id.desc())
                .limit(1)
            )
            return ProjectReview(
                project_id=project.project_id,
                project_version=project.project_version,
                project_stage=project.project_stage,
                project_status=project.project_status,
                project_name=project.project_name,
                research_topic=project.research_topic,
                updated_at=project.updated_at,
                formal_object_count=int(formal_object_count or 0),
                object_counts_by_collection=counts_by_collection,
                object_counts_by_object_status=counts_by_status,
                object_counts_by_confirmation_status=counts_by_confirmation,
                pending_update_count=int(pending_update_count or 0),
                latest_version_record=(
                    VersionRecord.model_validate(latest_record.object_json) if latest_record is not None else None
                ),
            )

    def confirm_pending_update(
        self,
        project_id: str,
        update_id: str,
        confirmed_by: str,
        confirmation_note: str | None = None,
    ) -> PendingUpdateRecord:
        """Confirm one supported append proposal as an object and a VersionRecord without commit."""
        pending_update = self._require_pending_update(project_id, update_id)
        project = self._require_project(project_id)
        memory_update = MemoryUpdate.model_validate(pending_update.memory_update_json)

        if memory_update.base_project_version != project.project_version:
            raise ProjectVersionConflictError(
                "MemoryUpdate base_project_version does not match the current project version."
            )

        collection_spec = self._supported_append_collection(memory_update)
        id_field, object_type = collection_spec
        if memory_update.new_value.get(id_field) != memory_update.target_object_id:
            raise TargetObjectMismatchError(
                "MemoryUpdate target_object_id does not match the target object's ID field."
            )

        existing_record_id = self._session.scalar(
            select(ProjectObject.record_id).where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_id == memory_update.target_object_id,
            )
        )
        if existing_record_id is not None:
            raise DuplicateProjectObjectError(
                "A formal project object with this project ID and object ID already exists."
            )

        confirmed_at = utc_now()
        object_json = dict(memory_update.new_value)
        if "confirmation_status" in object_json:
            object_json["confirmation_status"] = "user_confirmed"
        if object_json.get("object_status") == "proposed":
            object_json["object_status"] = "user_confirmed"

        object_created_at = self._object_created_at(object_json, memory_update.created_at)
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        confirmed_object = ProjectObject(
            object_id=memory_update.target_object_id,
            project_id=project_id,
            object_collection=memory_update.target_collection,
            object_type=object_type,
            object_status=object_json.get("object_status", "user_confirmed"),
            confirmation_status="user_confirmed",
            content_nature=object_json.get("content_nature"),
            source_agent=memory_update.source_agent,
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=object_json,
            created_at=object_created_at,
            updated_at=confirmed_at,
        )
        version_record_id = generate_version_record_id()
        version_record_json = {
            "version_record_id": version_record_id,
            "project_version": next_project_version,
            "previous_project_version": previous_project_version,
            "change_type": f"append_{memory_update.target_collection}",
            "changed_object_ids": [memory_update.target_object_id],
            "change_summary": "经用户确认写入正式项目对象",
            "change_reason": "专业 Agent 输出，经用户确认写入",
            "changed_by": "AG00_Zhiyan_Main",
            "source_agent": memory_update.source_agent,
            "confirmation_status": "user_confirmed",
            "created_at": confirmed_at.isoformat(),
        }
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent=memory_update.source_agent,
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=version_record_json,
            created_at=confirmed_at,
            updated_at=confirmed_at,
        )
        project.project_version = next_project_version
        project.updated_at = confirmed_at
        pending_update.processing_status = "confirmed"
        pending_update.processed_at = confirmed_at
        pending_update.processed_by = confirmed_by
        pending_update.processing_note = confirmation_note
        self._session.add_all([confirmed_object, version_record])
        self._session.flush()
        return self._to_pending_update_record(pending_update)

    def confirm_pending_updates(
        self,
        project_id: str,
        update_ids: Sequence[str],
        confirmed_by: str,
        confirmation_note: str | None = None,
    ) -> list[PendingUpdateRecord]:
        """Confirm one same-version batch atomically and increment the project once."""
        normalized_ids = list(dict.fromkeys(update_ids))
        if not normalized_ids:
            raise ValueError("At least one pending update is required.")
        if len(normalized_ids) != len(list(update_ids)):
            raise DuplicatePendingUpdateError("The confirmation batch contains duplicate update IDs.")

        project = self._require_project(project_id)
        pending_updates = [self._require_pending_update(project_id, update_id) for update_id in normalized_ids]
        memory_updates = [MemoryUpdate.model_validate(record.memory_update_json) for record in pending_updates]
        base_versions = {update.base_project_version for update in memory_updates}
        if base_versions != {project.project_version}:
            raise ProjectVersionConflictError(
                "All MemoryUpdates in the confirmation batch must match the current project version."
            )
        source_agents = {update.source_agent for update in memory_updates}
        if len(source_agents) != 1:
            raise ValueError("A confirmation batch must contain updates from one source Agent.")

        prepared: list[tuple[PendingUpdate, MemoryUpdate, str, str]] = []
        target_ids: set[str] = set()
        for pending_update, memory_update in zip(pending_updates, memory_updates, strict=True):
            id_field, object_type = self._supported_append_collection(memory_update)
            if memory_update.new_value.get(id_field) != memory_update.target_object_id:
                raise TargetObjectMismatchError(
                    "MemoryUpdate target_object_id does not match the target object's ID field."
                )
            if memory_update.target_object_id in target_ids:
                raise DuplicateProjectObjectError("A confirmation batch contains duplicate target object IDs.")
            target_ids.add(memory_update.target_object_id)
            existing_record_id = self._session.scalar(
                select(ProjectObject.record_id).where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_id == memory_update.target_object_id,
                )
            )
            if existing_record_id is not None:
                raise DuplicateProjectObjectError(
                    "A formal project object with this project ID and object ID already exists."
                )
            prepared.append((pending_update, memory_update, id_field, object_type))

        confirmed_at = utc_now()
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        confirmed_objects: list[ProjectObject] = []
        for pending_update, memory_update, _id_field, object_type in prepared:
            object_json = dict(memory_update.new_value)
            if "confirmation_status" in object_json:
                object_json["confirmation_status"] = "user_confirmed"
            if object_json.get("object_status") == "proposed":
                object_json["object_status"] = "user_confirmed"
            confirmed_objects.append(
                ProjectObject(
                    object_id=memory_update.target_object_id,
                    project_id=project_id,
                    object_collection=memory_update.target_collection,
                    object_type=object_type,
                    object_status=object_json.get("object_status", "user_confirmed"),
                    confirmation_status="user_confirmed",
                    content_nature=object_json.get("content_nature"),
                    source_agent=memory_update.source_agent,
                    source_agent_version=None,
                    schema_version="1.0.0",
                    object_version=1,
                    object_json=object_json,
                    created_at=self._object_created_at(object_json, memory_update.created_at),
                    updated_at=confirmed_at,
                )
            )
            pending_update.processing_status = "confirmed"
            pending_update.processed_at = confirmed_at
            pending_update.processed_by = confirmed_by
            pending_update.processing_note = confirmation_note

        version_record_id = generate_version_record_id()
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent=next(iter(source_agents)),
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json={
                "version_record_id": version_record_id,
                "project_version": next_project_version,
                "previous_project_version": previous_project_version,
                "change_type": "append_batch",
                "changed_object_ids": [update.target_object_id for update in memory_updates],
                "change_summary": "经用户确认批量写入正式项目对象",
                "change_reason": "专业 Agent 输出，经用户确认写入",
                "changed_by": confirmed_by,
                "source_agent": next(iter(source_agents)),
                "confirmation_status": "user_confirmed",
                "created_at": confirmed_at.isoformat(),
            },
            created_at=confirmed_at,
            updated_at=confirmed_at,
        )
        project.project_version = next_project_version
        project.updated_at = confirmed_at
        self._session.add_all([*confirmed_objects, version_record])
        self._session.flush()
        return [self._to_pending_update_record(record) for record in pending_updates]

    def reject_pending_update(
        self,
        project_id: str,
        update_id: str,
        rejected_by: str,
        rejection_note: str | None = None,
    ) -> PendingUpdateRecord:
        """Reject one pending proposal without writing objects or changing project version."""
        pending_update = self._require_pending_update(project_id, update_id)
        rejected_at = utc_now()
        pending_update.processing_status = "rejected"
        pending_update.processed_at = rejected_at
        pending_update.processed_by = rejected_by
        pending_update.processing_note = rejection_note
        self._session.flush()
        return self._to_pending_update_record(pending_update)

    @staticmethod
    def _to_context(project: Project) -> ResearchProjectContext:
        return ResearchProjectContext(
            schema_version="1.0.0",
            project_id=project.project_id,
            project_version=project.project_version,
            project_name=project.project_name,
            owner_display_name=project.owner_display_name,
            research_domain=project.research_domain_json,
            project_stage=project.project_stage,
            project_status=project.project_status,
            created_at=project.created_at,
            updated_at=project.updated_at,
            research_topic=project.research_topic,
            research_background=project.research_background,
            research_objective=project.research_objective,
            research_constraints=project.research_constraints_json,
            input_files=[],
            sources=[],
            evidence=[],
            claims=[],
            research_questions=[],
            candidate_innovations=[],
            hypotheses=[],
            dataset_conditions={},
            experiment_plans=[],
            evaluation_metrics=[],
            results=[],
            conclusions=[],
            academic_materials=[],
            advisor_feedback=[],
            decision_records=[],
            evidence_graph=EvidenceGraph(),
            version_history=[],
            privacy=ProjectPrivacy.model_validate(project.privacy_json),
        )

    @staticmethod
    def _to_pending_update_record(record: PendingUpdate) -> PendingUpdateRecord:
        return PendingUpdateRecord(
            update_id=record.update_id,
            project_id=record.project_id,
            base_project_version=record.base_project_version,
            request_id=record.request_id,
            trace_id=record.trace_id,
            source_agent=record.source_agent,
            memory_update=MemoryUpdate.model_validate(record.memory_update_json),
            processing_status=record.processing_status,
            processed_at=record.processed_at,
            processed_by=record.processed_by,
            processing_note=record.processing_note,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_agent_trace_record(record: AgentTrace) -> AgentTraceRecord:
        return AgentTraceRecord(
            trace_id=record.trace_id,
            project_id=record.project_id,
            request_id=record.request_id,
            response_id=record.response_id,
            agent_id=record.agent_id,
            agent_version=record.agent_version,
            task_type=record.task_type,
            call_status=record.call_status,
            request_json=deepcopy(record.request_json),
            response_json=deepcopy(record.response_json),
            error_code=record.error_code,
            error_message=record.error_message,
            started_at=record.started_at,
            completed_at=record.completed_at,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_formal_project_object(record: ProjectObject) -> FormalProjectObject:
        return FormalProjectObject(
            object_id=record.object_id,
            object_collection=record.object_collection,
            object_type=record.object_type,
            object_status=record.object_status,
            confirmation_status=record.confirmation_status,
            object_version=record.object_version,
            content_nature=record.content_nature,
            source_agent=record.source_agent,
            source_agent_version=record.source_agent_version,
            schema_version=record.schema_version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            object_json=deepcopy(record.object_json),
        )

    def _grouped_object_counts(self, project_id: str, column: Any) -> dict[str, int]:
        """Count formal (non-audit) objects by one exact persisted column without mutation."""
        statement = (
            select(column, func.count())
            .where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection != "version_history",
            )
            .group_by(column)
        )
        return {str(value): int(count) for value, count in self._session.execute(statement)}

    def _require_project(self, project_id: str) -> Project:
        project = self._session.get(Project, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project does not exist: {project_id}")
        return project

    def _require_pending_update(self, project_id: str, update_id: str) -> PendingUpdate:
        pending_update = self._session.scalar(
            select(PendingUpdate).where(
                PendingUpdate.project_id == project_id,
                PendingUpdate.update_id == update_id,
            )
        )
        if pending_update is None:
            raise PendingUpdateNotFoundError("The pending update does not belong to this project.")
        if pending_update.processing_status != "pending":
            raise PendingUpdateDecisionStateError("Only pending updates can be confirmed or rejected.")
        return pending_update

    @staticmethod
    def _supported_append_collection(memory_update: MemoryUpdate) -> tuple[str, str]:
        supported_collections = {
            "sources": ("source_id", "Source"),
            "evidence": ("evidence_id", "EvidenceItem"),
            "claims": ("claim_id", "ClaimItem"),
            "research_questions": ("research_question_id", "ResearchQuestion"),
            "candidate_innovations": ("innovation_id", "CandidateInnovation"),
            "hypotheses": ("hypothesis_id", "ResearchHypothesis"),
            "experiment_plans": ("experiment_plan_id", "ExperimentPlan"),
            "evaluation_metrics": ("metric_id", "EvaluationMetric"),
            "results": ("result_id", "Result"),
            "conclusions": ("conclusion_id", "Conclusion"),
            "academic_materials": ("academic_material_id", "AcademicMaterial"),
        }
        if memory_update.operation.value != "append":
            raise UnsupportedMemoryUpdateError("Only MemoryUpdate.operation='append' is supported.")
        collection_spec = supported_collections.get(memory_update.target_collection)
        if collection_spec is None:
            raise UnsupportedMemoryUpdateError("This target collection is not supported for confirmation.")
        return collection_spec

    @staticmethod
    def _object_created_at(object_json: dict[str, Any], fallback: datetime) -> datetime:
        value = object_json.get("created_at")
        if value is None:
            return fallback
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        raise ValueError("Object created_at must be an ISO 8601 timestamp when present.")
