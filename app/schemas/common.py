"""Shared nested objects for the public v1.0.0 transport contract."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import (
    ArtifactType,
    ConfirmationStatus,
    ContentNature,
    ErrorCode,
    EvidenceLevel,
    EvidenceRelation,
    MemoryUpdateOperation,
    ObjectStatus,
    PrivacyLevel,
    TaskType,
)

RequestId = Annotated[str, Field(pattern=r"^REQ-.+")]
ResponseId = Annotated[str, Field(pattern=r"^RSP-.+")]
TraceId = Annotated[str, Field(pattern=r"^TRC-.+")]
ProjectId = Annotated[str, Field(pattern=r"^PRJ-.+")]
FileId = Annotated[str, Field(pattern=r"^FILE-.+")]
SourceId = Annotated[str, Field(pattern=r"^SRC-.+")]
EvidenceId = Annotated[str, Field(pattern=r"^EVD-.+")]
ClaimId = Annotated[str, Field(pattern=r"^CLM-.+")]
ArtifactId = Annotated[str, Field(pattern=r"^ART-.+")]
UpdateId = Annotated[str, Field(pattern=r"^UPD-.+")]
ActionId = Annotated[str, Field(pattern=r"^ACT-.+")]
ContractObjectId = Annotated[str, Field(pattern=r"^[A-Z]+-.+")]


class ContractModel(BaseModel):
    """Forbid undocumented fields so contract drift fails early."""

    model_config = ConfigDict(extra="forbid")


class FileRef(ContractModel):
    file_id: FileId
    file_name: str
    mime_type: str
    file_url: str
    source_type: str | None = None
    privacy_level: PrivacyLevel
    purpose: str
    uploaded_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceItem(ContractModel):
    evidence_id: EvidenceId
    source_id: SourceId
    source_type: str
    evidence_level: EvidenceLevel
    title: str
    authors: list[str]
    year: int | None
    venue_or_publisher: str | None
    doi: str | None
    url: str | None
    file_id: FileId | None
    section: str | None
    page: int | None
    evidence_summary: str
    content_nature: ContentNature
    supports_claim_ids: list[ClaimId]
    relation: EvidenceRelation
    relevance_score: float | None
    verification_status: str
    access_status: str
    created_by: str
    created_at: datetime


class ClaimItem(ContractModel):
    claim_id: ClaimId
    claim_text: str
    content_nature: ContentNature
    evidence_ids: list[EvidenceId]
    confidence_status: str
    limitations: list[str]
    confirmation_status: ConfirmationStatus
    created_by: str
    created_at: datetime
    version: int = Field(ge=1)


class Artifact(ContractModel):
    artifact_id: ArtifactId
    artifact_type: ArtifactType
    title: str
    content_type: str
    summary: str
    content: Any | None
    structured_data: dict[str, Any]
    file_ref: FileRef | None
    source_agent: str
    source_agent_version: str
    object_status: ObjectStatus
    confirmation_status: ConfirmationStatus
    evidence_ids: list[EvidenceId]
    created_at: datetime
    version: int = Field(ge=1)


class MemoryUpdate(ContractModel):
    update_id: UpdateId
    operation: MemoryUpdateOperation
    target_collection: str
    target_object_id: ContractObjectId
    base_project_version: int = Field(ge=1)
    new_value: dict[str, Any]
    reason: str
    source_agent: str
    requires_confirmation: bool
    confirmation_status: ConfirmationStatus
    created_at: datetime


class ErrorItem(ContractModel):
    error_code: ErrorCode
    message: str
    field: str | None
    recoverable: bool
    suggested_action: str | None


class WarningItem(ContractModel):
    warning_code: str
    message: str
    affected_object_ids: list[ContractObjectId]
    suggested_action: str | None


class NextAction(ContractModel):
    action_id: ActionId
    label: str
    target_task_type: TaskType
    required_object_ids: list[ContractObjectId]
    requires_user_confirmation: bool


class ResponseQuality(ContractModel):
    schema_valid: bool
    citation_check: str
    evidence_coverage: float | None
    needs_human_review: bool


class AgentCaller(ContractModel):
    agent_id: str
    agent_version: str


class RequestedOutput(ContractModel):
    language: str
    formats: list[str]
    citation_required: bool
