"""AG00-only AG01 execution, sanitized trace persistence, and proposal staging."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Protocol, Sequence

from sqlalchemy.orm import Session

from app.adapters.xingchen.ag01_client import (
    AG01_AGENT_ID,
    XingchenAg01CallResult,
    XingchenCallState,
)
from app.persistence.repositories import (
    AgentTraceRecord,
    DuplicatePendingUpdateError,
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
)
from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem, MemoryUpdate
from app.schemas.enums import ErrorCode, ResponseStatus


class Ag01Invoker(Protocol):
    """Minimal injected boundary for the P4-2 adapter or an offline test double."""

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Return the adapter's already-sanitized result."""


class MemoryUpdateStagingState(str, Enum):
    """Internal audit state for the optional pending-update step."""

    NOT_APPLICABLE = "not_applicable"
    STAGED = "staged"
    REJECTED = "rejected"


@dataclass(frozen=True)
class Ag01ExecutionResult:
    """Internal AG00 result; no vendor envelope, configuration, or secret is retained."""

    call_result: XingchenAg01CallResult
    trace_record: AgentTraceRecord
    staged_update_ids: tuple[str, ...]
    staging_state: MemoryUpdateStagingState
    errors: tuple[ErrorItem, ...]


def execute_ag01_request(
    agent_request: AgentRequest,
    *,
    client: Ag01Invoker,
    repository: ProjectMemoryRepository,
    session: Session,
    agent_id: str = AG01_AGENT_ID,
) -> Ag01ExecutionResult:
    """Invoke one injected Agent result, trace it, and stage only eligible proposals.

    The caller owns transaction completion. This service only invokes repository methods
    that flush; its savepoint isolates rejected staging from the durable audit trace.
    """
    if not isinstance(agent_request, AgentRequest):
        raise TypeError("execute_ag01_request accepts only a validated AgentRequest object.")

    started_at = _utc_now()
    try:
        call_result = client.invoke(agent_request)
    except Exception:
        call_result = XingchenAg01CallResult(
            call_state=XingchenCallState.FAILED,
            agent_response=None,
            response_json=None,
            errors=[
                ErrorItem(
                    error_code=ErrorCode.SUBFLOW_FAILED,
                    message="The specialist Agent invocation failed.",
                    field=None,
                    recoverable=True,
                    suggested_action="Review the Agent result before retrying.",
                )
            ],
        )
    if not isinstance(call_result, XingchenAg01CallResult):
        raise TypeError("The injected AG01 client must return XingchenAg01CallResult.")

    completed_at = _utc_now()
    trace_record = repository.record_agent_trace(
        agent_request=agent_request,
        agent_id=agent_id,
        call_status=call_result.call_state.value,
        agent_response=call_result.agent_response,
        errors=call_result.errors,
        started_at=started_at,
        completed_at=completed_at,
    )

    response = call_result.agent_response
    execution_errors = list(call_result.errors)
    if not _is_staging_candidate(agent_request, call_result, response):
        if response is not None and response.status not in {
            ResponseStatus.SUCCESS,
            ResponseStatus.PARTIAL_SUCCESS,
        }:
            execution_errors.extend(response.errors)
        return Ag01ExecutionResult(
            call_result=call_result,
            trace_record=trace_record,
            staged_update_ids=(),
            staging_state=MemoryUpdateStagingState.NOT_APPLICABLE,
            errors=tuple(execution_errors),
        )

    assert response is not None
    consistency_error = _response_consistency_error(agent_request, response)
    if consistency_error is not None:
        return Ag01ExecutionResult(
            call_result=call_result,
            trace_record=trace_record,
            staged_update_ids=(),
            staging_state=MemoryUpdateStagingState.REJECTED,
            errors=(consistency_error,),
        )

    version_error = _memory_update_version_error(agent_request, response.memory_updates)
    if version_error is not None:
        return Ag01ExecutionResult(
            call_result=call_result,
            trace_record=trace_record,
            staged_update_ids=(),
            staging_state=MemoryUpdateStagingState.REJECTED,
            errors=(version_error,),
        )

    demo_only_error = _demo_only_update_error(agent_request, response.memory_updates)
    if demo_only_error is not None:
        return Ag01ExecutionResult(
            call_result=call_result,
            trace_record=trace_record,
            staged_update_ids=(),
            staging_state=MemoryUpdateStagingState.REJECTED,
            errors=(demo_only_error,),
        )

    try:
        with session.begin_nested():
            staged = repository.stage_memory_updates(
                agent_request.project_id,
                response.memory_updates,
                request_id=agent_request.request_id,
                trace_id=agent_request.trace_id,
            )
    except (ProjectVersionConflictError, DuplicatePendingUpdateError, ProjectNotFoundError, TypeError) as error:
        staging_error = _safe_staging_error(error)
        return Ag01ExecutionResult(
            call_result=call_result,
            trace_record=trace_record,
            staged_update_ids=(),
            staging_state=MemoryUpdateStagingState.REJECTED,
            errors=(staging_error,),
        )

    return Ag01ExecutionResult(
        call_result=call_result,
        trace_record=trace_record,
        staged_update_ids=tuple(record.update_id for record in staged),
        staging_state=MemoryUpdateStagingState.STAGED,
        errors=tuple(execution_errors),
    )


def _is_staging_candidate(
    agent_request: AgentRequest,
    call_result: XingchenAg01CallResult,
    response: AgentResponse | None,
) -> bool:
    return (
        call_result.call_state is XingchenCallState.SUCCESS
        and response is not None
        and response.status in {ResponseStatus.SUCCESS, ResponseStatus.PARTIAL_SUCCESS}
        and bool(response.memory_updates)
    )


def _response_consistency_error(
    agent_request: AgentRequest, response: AgentResponse
) -> ErrorItem | None:
    if response.project_id != agent_request.project_id:
        return ErrorItem(
            error_code=ErrorCode.INVALID_REQUEST,
            message="The Agent response project does not match the request project.",
            field="project_id",
            recoverable=False,
            suggested_action="Refresh the project context and submit a correlated request.",
        )
    return None


def _memory_update_version_error(
    agent_request: AgentRequest, memory_updates: Sequence[MemoryUpdate]
) -> ErrorItem | None:
    if any(update.base_project_version != agent_request.base_project_version for update in memory_updates):
        return ErrorItem(
            error_code=ErrorCode.PROJECT_VERSION_CONFLICT,
            message="A MemoryUpdate version does not match the request version.",
            field="memory_updates.base_project_version",
            recoverable=True,
            suggested_action="Refresh the project context before generating new update proposals.",
        )
    return None


def _demo_only_update_error(
    agent_request: AgentRequest, memory_updates: Sequence[MemoryUpdate]
) -> ErrorItem | None:
    """Keep demo data from becoming an unmarked project fact downstream."""
    rows = agent_request.payload.get("structured_results")
    contains_demo_only = isinstance(rows, list) and any(
        isinstance(row, dict) and row.get("demo_only") is True for row in rows
    )
    if not contains_demo_only:
        return None
    affected_updates = [
        update
        for update in memory_updates
        if update.target_collection in {"results", "conclusions"}
    ]
    if affected_updates and any(update.new_value.get("demo_only") is not True for update in affected_updates):
        return ErrorItem(
            error_code=ErrorCode.INVALID_REQUEST,
            message="Demo-only result updates must preserve demo_only=true before staging.",
            field="memory_updates.new_value.demo_only",
            recoverable=True,
            suggested_action="Update the AG03 result and conclusion output mappings to retain the demo-only boundary.",
        )
    return None


def _safe_staging_error(error: Exception) -> ErrorItem:
    if isinstance(error, ProjectVersionConflictError):
        code = ErrorCode.PROJECT_VERSION_CONFLICT
        field = "memory_updates.base_project_version"
    elif isinstance(error, ProjectNotFoundError):
        code = ErrorCode.PROJECT_NOT_FOUND
        field = "project_id"
    else:
        code = ErrorCode.INVALID_REQUEST
        field = "memory_updates"
    return ErrorItem(
        error_code=code,
        message="Agent MemoryUpdate staging was rejected.",
        field=field,
        recoverable=True,
        suggested_action="Review the project context and update proposal identifiers before retrying.",
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
