"""Internal AG01 payload and request-preparation result DTOs."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agent import AgentRequest
from app.schemas.common import ErrorItem, FileRef
from app.schemas.router import RouterDecision


class Ag01ResearchInsightPayload(BaseModel):
    """The fixed P4-1 AG01 research-insight payload shape."""

    model_config = ConfigDict(extra="forbid")

    research_topic: str
    research_background: str | None
    existing_ideas: list[Any] = Field(default_factory=list)
    focus_questions: list[Any] = Field(default_factory=list)
    research_constraints: list[str] = Field(default_factory=list)
    uploaded_document_refs: list[FileRef] = Field(default_factory=list)
    knowledge_base_scope: tuple[
        Literal["KB01_AI_CS_Authoritative"],
        Literal["KB03_AI_Paper_Corpus"],
        Literal["KB04_Project_Cases"],
    ] = (
        "KB01_AI_CS_Authoritative",
        "KB03_AI_Paper_Corpus",
        "KB04_Project_Cases",
    )
    requested_tasks: tuple[
        Literal["literature_evidence"],
        Literal["method_comparison"],
        Literal["research_gap"],
        Literal["candidate_innovations"],
    ] = (
        "literature_evidence",
        "method_comparison",
        "research_gap",
        "candidate_innovations",
    )


class RequestPreparationStatus(str, Enum):
    """Internal P4-1 outcome; it is not an AgentResponse status."""

    READY = "ready"
    NEED_USER_INPUT = "need_user_input"
    BLOCKED = "blocked"


class Ag01RequestPreparationResult(BaseModel):
    """Structured result that carries a Router decision and an optional validated request."""

    model_config = ConfigDict(extra="forbid")

    router_decision: RouterDecision
    status: RequestPreparationStatus
    agent_request: AgentRequest | None
    request_json: str | None
    errors: list[ErrorItem] = Field(default_factory=list)
