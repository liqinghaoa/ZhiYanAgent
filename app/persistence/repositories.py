"""Synchronous ProjectMemory project lifecycle repository without business services."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.ids import generate_project_id
from app.persistence.models import Project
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
