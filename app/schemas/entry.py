"""Internal AG00 entry and project-resolution DTOs, separate from public Agent transport."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ErrorItem, FileRef, ProjectId
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext


class ResolutionStatus(str, Enum):
    """Internal status for pre-routing project resolution only."""

    READY = "ready"
    FAILED = "failed"


class ResolutionSource(str, Enum):
    """The deterministic origin of a resolved project context."""

    EXPLICIT_PROJECT = "explicit_project"
    SESSION_RESTORE = "session_restore"
    NEW_PROJECT = "new_project"


class Ag00UserInput(BaseModel):
    """AG00 section-27.1 user entry, before routing or AgentRequest construction."""

    model_config = ConfigDict(extra="forbid")

    user_query: str
    project_id: ProjectId | None = None
    session_id: str
    input_files: list[FileRef] = Field(default_factory=list)
    requested_language: str = "zh-CN"

    @field_validator("user_query", "session_id")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        """Reject whitespace-only entry values while keeping no user text in persistence."""
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("must be a non-empty string")
        return normalized_value


class ResolvedProjectContext(BaseModel):
    """Internal context-resolution result for a later AG00 orchestration step."""

    model_config = ConfigDict(extra="forbid")

    resolution_status: ResolutionStatus
    resolution_source: ResolutionSource
    project_context: ResearchProjectContext | None
    context_snapshot: ProjectContextSnapshot | None
    errors: list[ErrorItem] = Field(default_factory=list)
