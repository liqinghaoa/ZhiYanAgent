"""Public v1.0.0 project context representations from contract section 15."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import ContractModel, ContractObjectId, FileRef, ProjectId
from app.schemas.enums import ConfirmationStatus, ProjectStage


VersionRecordId = Annotated[str, Field(pattern=r"^VER-.+")]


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
    metric_ids: list[str] = Field(default_factory=list)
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


class AgentExecutionContext(ContractModel):
    """Server-only, authorized object bodies for one specialist execution."""

    project_id: ProjectId
    project_version: int = Field(ge=1)
    selected_object_refs: SelectedObjectRefs = Field(default_factory=SelectedObjectRefs)
    relevant_objects: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    source_object_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class VersionRecord(ContractModel):
    """Public section-32.3 audit record for one confirmed project version change."""

    version_record_id: VersionRecordId
    project_version: int = Field(ge=1)
    previous_project_version: int = Field(ge=1)
    change_type: str
    changed_object_ids: list[ContractObjectId]
    change_summary: str
    change_reason: str
    changed_by: str
    source_agent: str
    confirmation_status: ConfirmationStatus
    created_at: datetime


class ProjectProfileUpdate(BaseModel):
    """Internal user-confirmed project-header update, not an Agent memory-update contract."""

    model_config = ConfigDict(extra="forbid")

    base_project_version: int = Field(ge=1)
    research_topic: str | None = None
    research_background: str | None = None
    research_objective: str | None = None
    research_constraints: list[str] | None = None

    @field_validator("research_topic", "research_background", "research_objective")
    @classmethod
    def normalize_non_blank_text(cls, value: str | None) -> str | None:
        """Accept only explicit, non-blank string replacements; null is rejected below."""
        if value is None:
            return value
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-blank string when provided")
        return normalized_value

    @field_validator("research_constraints")
    @classmethod
    def normalize_constraints(cls, value: list[str] | None) -> list[str] | None:
        """Accept a deliberate list update only when every constraint is non-blank."""
        if value is None:
            return value
        normalized_constraints = [constraint.strip() for constraint in value]
        if any(not constraint for constraint in normalized_constraints):
            raise ValueError("must not contain blank constraint strings")
        return normalized_constraints

    @field_validator("research_constraints", mode="before")
    @classmethod
    def require_constraint_string_list(cls, value: object) -> object:
        """Do not coerce other containers or values into the contract's explicit string list."""
        if value is None:
            return value
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError("must be a list of strings when provided")
        return value

    @model_validator(mode="after")
    def require_non_null_update_field(self) -> "ProjectProfileUpdate":
        """Keep omitted fields unchanged and disallow null as an implicit clear operation."""
        update_fields = {
            "research_topic",
            "research_background",
            "research_objective",
            "research_constraints",
        }
        provided_fields = self.model_fields_set & update_fields
        if not provided_fields:
            raise ValueError("at least one project profile field must be provided")
        if any(getattr(self, field_name) is None for field_name in provided_fields):
            raise ValueError("explicit null is not supported for project profile updates")
        return self

    @property
    def provided_fields(self) -> tuple[str, ...]:
        """Return only intentionally supplied update fields in a stable audit order."""
        ordered_fields = (
            "research_topic",
            "research_background",
            "research_objective",
            "research_constraints",
        )
        return tuple(field_name for field_name in ordered_fields if field_name in self.model_fields_set)
