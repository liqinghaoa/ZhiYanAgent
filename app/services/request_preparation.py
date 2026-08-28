"""Offline construction and validation of AG01 AgentRequest payloads without any invocation."""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.ids import generate_request_id, generate_trace_id
from app.schemas.ag01 import (
    Ag01RequestPreparationResult,
    Ag01ResearchInsightPayload,
    RequestPreparationStatus,
)
from app.schemas.agent import AgentRequest
from app.schemas.common import AgentCaller, ErrorItem, RequestedOutput
from app.schemas.entry import Ag00UserInput
from app.schemas.enums import ErrorCode, PrivacyLevel, TaskType
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget


AG00_AGENT_ID = "AG00_Zhiyan_Main"
AG00_AGENT_VERSION = "0.2.0-dev"


def prepare_ag01_request(
    user_input: Ag00UserInput,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
    router_decision: RouterDecision,
) -> Ag01RequestPreparationResult:
    """Build one validated AG01 request only after deterministic local pre-call checks pass."""
    allowed_files = [
        file_ref
        for file_ref in user_input.input_files
        if file_ref.privacy_level is not PrivacyLevel.SENSITIVE_REJECTED
    ]
    if len(allowed_files) != len(user_input.input_files):
        return _blocked_sensitive_file(router_decision)

    if not _is_ag01_research_insight_ready(router_decision):
        return Ag01RequestPreparationResult(
            router_decision=router_decision,
            status=(
                RequestPreparationStatus.BLOCKED
                if router_decision.decision_status is RouterDecisionStatus.BLOCKED
                else RequestPreparationStatus.NEED_USER_INPUT
            ),
            agent_request=None,
            request_json=None,
            errors=router_decision.errors,
        )

    if not _has_text(project_context.research_topic):
        return _missing_required_field(router_decision, "payload.research_topic")
    if not _has_text(project_context.research_background) and not allowed_files:
        return _missing_required_field(router_decision, "payload.research_background_or_document")

    payload = Ag01ResearchInsightPayload(
        research_topic=project_context.research_topic,
        research_background=project_context.research_background,
        existing_ideas=[],
        focus_questions=[],
        research_constraints=project_context.research_constraints,
        uploaded_document_refs=allowed_files,
    )
    if not payload.requested_tasks:
        return _missing_required_field(router_decision, "payload.requested_tasks")

    agent_request = AgentRequest(
        schema_version="1.0.0",
        request_id=generate_request_id(),
        trace_id=generate_trace_id(),
        project_id=project_context.project_id,
        base_project_version=project_context.project_version,
        session_id=user_input.session_id,
        task_type=TaskType.RESEARCH_INSIGHT,
        user_query=user_input.user_query,
        input_files=allowed_files,
        context_snapshot=context_snapshot.model_dump(mode="json"),
        payload=payload.model_dump(mode="json"),
        requested_output=RequestedOutput(
            language=user_input.requested_language,
            formats=["structured_json", "summary_text"],
            citation_required=True,
        ),
        caller=AgentCaller(agent_id=AG00_AGENT_ID, agent_version=AG00_AGENT_VERSION),
        created_at=datetime.now(timezone.utc),
    )
    request_json = agent_request.model_dump_json()
    validated_request = AgentRequest.model_validate_json(request_json)
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.READY,
        agent_request=validated_request,
        request_json=request_json,
        errors=[],
    )


def _is_ag01_research_insight_ready(router_decision: RouterDecision) -> bool:
    """Require the exact P3-1 decision shape before allocating request or trace identifiers."""
    return (
        router_decision.detected_task_type is TaskType.RESEARCH_INSIGHT
        and router_decision.route_target is RouterRouteTarget.AG01_RESEARCH_INSIGHT
        and router_decision.decision_status is RouterDecisionStatus.READY
    )


def _missing_required_field(
    router_decision: RouterDecision, field_name: str
) -> Ag01RequestPreparationResult:
    """Block construction locally until one required AG01 research field is supplied."""
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.NEED_USER_INPUT,
        agent_request=None,
        request_json=None,
        errors=[
            ErrorItem(
                error_code=ErrorCode.MISSING_REQUIRED_FIELD,
                message="A required AG01 research-insight field is missing.",
                field=field_name,
                recoverable=True,
                suggested_action="Provide the missing research information before continuing.",
            )
        ],
    )


def _blocked_sensitive_file(router_decision: RouterDecision) -> Ag01RequestPreparationResult:
    """Reject the complete input set when any file is already marked sensitive_rejected."""
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.BLOCKED,
        agent_request=None,
        request_json=None,
        errors=[
            ErrorItem(
                error_code=ErrorCode.SENSITIVE_DATA_REJECTED,
                message="A sensitive-rejected file cannot be passed to a specialist Agent.",
                field="input_files",
                recoverable=True,
                suggested_action="Remove the sensitive file or provide a deidentified replacement.",
            )
        ],
    )


def _has_text(value: str | None) -> bool:
    """Treat absent and whitespace-only persisted context as unavailable without inferring content."""
    return value is not None and bool(value.strip())
