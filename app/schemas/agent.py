"""Unified AgentRequest and AgentResponse transport contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import (
    AgentCaller,
    Artifact,
    ContractModel,
    ErrorItem,
    EvidenceItem,
    FileRef,
    MemoryUpdate,
    NextAction,
    ProjectId,
    RequestId,
    RequestedOutput,
    ResponseId,
    ResponseQuality,
    TraceId,
    WarningItem,
)
from app.schemas.enums import ResponseStatus, TaskType


class AgentRequest(ContractModel):
    schema_version: Literal["1.0.0"]
    request_id: RequestId
    trace_id: TraceId
    project_id: ProjectId
    base_project_version: int = Field(ge=1)
    session_id: str | None = None
    task_type: TaskType
    user_query: str
    input_files: list[FileRef] = Field(default_factory=list)
    context_snapshot: dict[str, Any]
    payload: dict[str, Any]
    requested_output: RequestedOutput | None = None
    caller: AgentCaller
    created_at: datetime


class AgentResponse(ContractModel):
    schema_version: Literal["1.0.0"]
    response_id: ResponseId
    request_id: RequestId
    trace_id: TraceId
    project_id: ProjectId
    base_project_version: int = Field(ge=1)
    agent_id: str
    agent_version: str
    task_type: TaskType
    status: ResponseStatus
    summary_text: str
    artifacts: list[Artifact]
    evidence: list[EvidenceItem]
    memory_updates: list[MemoryUpdate]
    warnings: list[WarningItem]
    errors: list[ErrorItem]
    next_actions: list[NextAction]
    quality: ResponseQuality
    created_at: datetime
