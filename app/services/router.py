"""Pure deterministic AG00 routing policy with no configuration, persistence, or I/O."""

from __future__ import annotations

from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode, TaskType
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget, RoutingInput


class DeterministicRouter:
    """Decide only how a pre-classified task may proceed in the current system state."""

    def decide(self, routing_input: RoutingInput) -> RouterDecision:
        """Return a deterministic decision without constructing a request or calling any dependency."""
        task_type = routing_input.task_type
        if task_type is TaskType.RESEARCH_INSIGHT:
            return self._research_insight_decision(routing_input)
        if task_type in {
            TaskType.EXPERIMENT_DESIGN,
            TaskType.RESULT_VALIDATION,
            TaskType.ACADEMIC_OUTPUT,
        }:
            return self._agent_unavailable_decision(routing_input)
        if task_type is TaskType.PROJECT_REVIEW:
            return self._project_review_decision(routing_input)
        return self._unknown_task_decision(routing_input)

    @staticmethod
    def _research_insight_decision(routing_input: RoutingInput) -> RouterDecision:
        missing_fields: list[str] = []
        if routing_input.project_id is None:
            missing_fields.append("project_id")
        if not _has_text(routing_input.research_topic):
            missing_fields.append("payload.research_topic")
        if not _has_text(routing_input.research_background) and not routing_input.has_parseable_document:
            missing_fields.append("payload.research_background_or_document")
        if not routing_input.requested_tasks:
            missing_fields.append("payload.requested_tasks")
        if missing_fields:
            return RouterDecision(
                detected_task_type=routing_input.task_type,
                detected_project_stage=routing_input.project_stage,
                required_fields_complete=False,
                missing_fields=missing_fields,
                route_target=RouterRouteTarget.NEED_USER_INPUT,
                decision_status=RouterDecisionStatus.NEED_USER_INPUT,
            )
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=True,
            route_target=RouterRouteTarget.AG01_RESEARCH_INSIGHT,
            decision_status=RouterDecisionStatus.READY,
        )

    @staticmethod
    def _agent_unavailable_decision(routing_input: RoutingInput) -> RouterDecision:
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=False,
            route_target=RouterRouteTarget.AGENT_UNAVAILABLE,
            decision_status=RouterDecisionStatus.BLOCKED,
            errors=[
                ErrorItem(
                    error_code=ErrorCode.AGENT_UNAVAILABLE,
                    message="The requested specialist Agent is not available through the self-hosted system.",
                    field=None,
                    recoverable=True,
                    suggested_action="Wait until its real API Gate and integration are available.",
                )
            ],
        )

    @staticmethod
    def _project_review_decision(routing_input: RoutingInput) -> RouterDecision:
        if routing_input.project_id is None:
            return RouterDecision(
                detected_task_type=routing_input.task_type,
                detected_project_stage=routing_input.project_stage,
                required_fields_complete=False,
                missing_fields=["project_id"],
                route_target=RouterRouteTarget.NEED_USER_INPUT,
                decision_status=RouterDecisionStatus.NEED_USER_INPUT,
            )
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=True,
            route_target=RouterRouteTarget.PROJECT_MEMORY_REVIEW,
            decision_status=RouterDecisionStatus.READY,
        )

    @staticmethod
    def _unknown_task_decision(routing_input: RoutingInput) -> RouterDecision:
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=False,
            route_target=RouterRouteTarget.NEED_USER_INPUT,
            decision_status=RouterDecisionStatus.NEED_USER_INPUT,
            errors=[
                ErrorItem(
                    error_code=ErrorCode.UNSUPPORTED_TASK_TYPE,
                    message="The task type is unsupported and will not be inferred automatically.",
                    field="task_type",
                    recoverable=True,
                    suggested_action="Provide a supported task type explicitly.",
                )
            ],
        )


def _has_text(value: str | None) -> bool:
    """Treat absent and whitespace-only optional context as missing without inferring content."""
    return value is not None and bool(value.strip())
