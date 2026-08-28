"""Synchronous ProjectMemory project lifecycle repository without business services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ids import generate_project_id
from app.persistence.models import PendingUpdate, Project
from app.schemas.common import MemoryUpdate
from app.schemas.enums import ProjectStage
from app.schemas.project import (
    EvidenceGraph,
    ProjectContextSnapshot,
    ProjectPrivacy,
    ResearchProjectContext,
    SelectedObjectRefs,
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
