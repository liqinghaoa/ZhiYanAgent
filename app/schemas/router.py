"""Internal deterministic AG00 routing DTOs; they are not user-entry contracts."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ErrorItem, ProjectId
from app.schemas.enums import ProjectStage, TaskType


class RouterRouteTarget(str, Enum):
    """The limited P3-1 targets; no target represents an API invocation."""

    AG01_RESEARCH_INSIGHT = "AG01_ResearchInsight"
    AG02_EXPERIMENT_DESIGN = "AG02_ExperimentDesign"
    AG03_RESULT_VALIDATION = "AG03_ResultValidation"
    AG04_ACADEMIC_OUTPUT = "AG04_AcademicOutput"
    AGENT_UNAVAILABLE = "AGENT_UNAVAILABLE"
    NEED_USER_INPUT = "NEED_USER_INPUT"
    PROJECT_MEMORY_REVIEW = "PROJECT_MEMORY_REVIEW"


class RouterDecisionStatus(str, Enum):
    """Internal routing outcomes distinct from public AgentResponse statuses."""

    READY = "ready"
    NEED_USER_INPUT = "need_user_input"
    BLOCKED = "blocked"


class RoutingInput(BaseModel):
    """Already-classified, structured input supplied to the deterministic Router only."""

    model_config = ConfigDict(extra="forbid")

    task_type: TaskType
    project_id: ProjectId | None = None
    project_stage: ProjectStage | None = None
    research_topic: str | None = None
    research_background: str | None = None
    has_parseable_document: bool = False
    requested_tasks: list[str] = Field(default_factory=list)


class RouterDecision(BaseModel):
    """Safe internal routing result; formal AgentRequest construction is deferred."""

    model_config = ConfigDict(extra="forbid")

    detected_task_type: TaskType
    detected_project_stage: ProjectStage | None
    required_fields_complete: bool
    missing_fields: list[str] = Field(default_factory=list)
    route_target: RouterRouteTarget
    decision_status: RouterDecisionStatus
    errors: list[ErrorItem] = Field(default_factory=list)
    suggested_next_agent: str | None = None
    request_json: None = None
