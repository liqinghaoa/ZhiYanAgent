"""Public v1.0.0 project context representations from contract section 15."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import ContractModel, FileRef, ProjectId
from app.schemas.enums import ProjectStage


class EvidenceGraph(ContractModel):
    """The empty-or-populated evidence graph shape defined by the public contract."""

    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


class ProjectPrivacy(ContractModel):
    """Project privacy state using the three contract-defined fields."""

    contains_sensitive_data: bool
    deidentification_confirmed: bool
    blocked_fields: list[str]


class SelectedObjectRefs(ContractModel):
    """References required by ProjectContextSnapshot section 15.2."""

    research_question_ids: list[str] = Field(default_factory=list)
    innovation_ids: list[str] = Field(default_factory=list)
    hypothesis_ids: list[str] = Field(default_factory=list)
    experiment_plan_ids: list[str] = Field(default_factory=list)
    result_ids: list[str] = Field(default_factory=list)


class ResearchProjectContext(ContractModel):
    """Complete project context, with object collections empty until later lifecycle work."""

    schema_version: Literal["1.0.0"]
    project_id: ProjectId
    project_version: int = Field(ge=1)
    project_name: str
    owner_display_name: str
    research_domain: list[str]
    project_stage: ProjectStage
    project_status: str
    created_at: datetime
    updated_at: datetime
    research_topic: str | None
    research_background: str | None
    research_objective: str | None
    research_constraints: list[str]
    input_files: list[FileRef] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    research_questions: list[dict[str, Any]] = Field(default_factory=list)
    candidate_innovations: list[dict[str, Any]] = Field(default_factory=list)
    hypotheses: list[dict[str, Any]] = Field(default_factory=list)
    dataset_conditions: dict[str, Any] = Field(default_factory=dict)
    experiment_plans: list[dict[str, Any]] = Field(default_factory=list)
    evaluation_metrics: list[dict[str, Any]] = Field(default_factory=list)
    results: list[dict[str, Any]] = Field(default_factory=list)
    conclusions: list[dict[str, Any]] = Field(default_factory=list)
    academic_materials: list[dict[str, Any]] = Field(default_factory=list)
    advisor_feedback: list[dict[str, Any]] = Field(default_factory=list)
    decision_records: list[dict[str, Any]] = Field(default_factory=list)
    evidence_graph: EvidenceGraph = Field(default_factory=EvidenceGraph)
    version_history: list[dict[str, Any]] = Field(default_factory=list)
    privacy: ProjectPrivacy


class ProjectContextSnapshot(ContractModel):
    """Minimal project context snapshot for a later AG00-to-specialist call."""

    project_id: ProjectId
    project_version: int = Field(ge=1)
    project_stage: ProjectStage
    research_topic: str | None
    research_background_summary: str | None
    selected_object_refs: SelectedObjectRefs = Field(default_factory=SelectedObjectRefs)
    relevant_objects: dict[str, Any] = Field(default_factory=dict)
    known_constraints: list[str] = Field(default_factory=list)
    pending_confirmations: list[dict[str, Any]] = Field(default_factory=list)
