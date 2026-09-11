"""Pure deterministic AG00 routing policy with no configuration, persistence, or I/O."""

from __future__ import annotations

from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode, ProjectStage, TaskType
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget, RoutingInput


class DeterministicRouter:
    """Decide only how a pre-classified task may proceed in the current system state."""

    def decide(self, routing_input: RoutingInput) -> RouterDecision:
        """Return a deterministic decision without constructing a request or calling any dependency."""
        task_type = routing_input.task_type
        if task_type is TaskType.RESEARCH_INSIGHT:
            return self._research_insight_decision(routing_input)
        if task_type is TaskType.EXPERIMENT_DESIGN:
            return self._specialist_decision(
                routing_input,
                RouterRouteTarget.AG02_EXPERIMENT_DESIGN,
                ProjectStage.RESEARCH_POSITIONING,
            )
        if task_type is TaskType.RESULT_VALIDATION:
            return self._specialist_decision(
                routing_input,
                RouterRouteTarget.AG03_RESULT_VALIDATION,
                ProjectStage.EXPERIMENT_EXECUTION_EXTERNAL,
            )
        if task_type is TaskType.ACADEMIC_OUTPUT:
            return self._specialist_decision(
                routing_input,
                RouterRouteTarget.AG04_ACADEMIC_OUTPUT,
                ProjectStage.CONCLUSION_VALIDATION,
            )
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
                suggested_next_agent=_suggested_agent(routing_input.project_stage),
            )
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=True,
            route_target=RouterRouteTarget.AG01_RESEARCH_INSIGHT,
            decision_status=RouterDecisionStatus.READY,
            suggested_next_agent="AG01",
        )

    @staticmethod
    def _specialist_decision(
        routing_input: RoutingInput,
        route_target: RouterRouteTarget,
        minimum_stage: ProjectStage,
    ) -> RouterDecision:
        suggested = route_target.value.split("_", 1)[0]
        if routing_input.project_id is None:
            return RouterDecision(
                detected_task_type=routing_input.task_type,
                detected_project_stage=None,
                required_fields_complete=True,
                route_target=route_target,
                decision_status=RouterDecisionStatus.READY,
                suggested_next_agent=suggested,
            )
        if routing_input.project_stage is None:
            return RouterDecision(
                detected_task_type=routing_input.task_type,
                detected_project_stage=None,
                required_fields_complete=False,
                missing_fields=["project_stage"],
                route_target=RouterRouteTarget.NEED_USER_INPUT,
                decision_status=RouterDecisionStatus.NEED_USER_INPUT,
                suggested_next_agent=None,
            )
        stage = routing_input.project_stage
        if stage is ProjectStage.ARCHIVED or _stage_rank(stage) < _stage_rank(minimum_stage):
            next_agent = _suggested_agent(stage)
            return RouterDecision(
                detected_task_type=routing_input.task_type,
                detected_project_stage=stage,
                required_fields_complete=False,
                route_target=RouterRouteTarget.NEED_USER_INPUT,
                decision_status=RouterDecisionStatus.BLOCKED,
                suggested_next_agent=next_agent,
                errors=[
                    ErrorItem(
                        error_code=ErrorCode.OUT_OF_SCOPE,
                        message="The requested specialist Agent is ahead of the current project stage.",
                        field="project_stage",
                        recoverable=True,
                        suggested_action=(
                            f"Complete the current-stage work with {next_agent} before continuing."
                            if next_agent else "Restore the project to an active stage before continuing."
                        ),
                    )
                ],
            )
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=True,
            route_target=route_target,
            decision_status=RouterDecisionStatus.READY,
            suggested_next_agent=suggested,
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
                suggested_next_agent=None,
            )
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=True,
            route_target=RouterRouteTarget.PROJECT_MEMORY_REVIEW,
            decision_status=RouterDecisionStatus.READY,
            suggested_next_agent=_suggested_agent(routing_input.project_stage),
        )

    @staticmethod
    def _unknown_task_decision(routing_input: RoutingInput) -> RouterDecision:
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=False,
            route_target=RouterRouteTarget.NEED_USER_INPUT,
            decision_status=RouterDecisionStatus.NEED_USER_INPUT,
            suggested_next_agent=_suggested_agent(routing_input.project_stage),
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


_STAGE_ORDER = (
    ProjectStage.NEW,
    ProjectStage.LITERATURE_REVIEW,
    ProjectStage.RESEARCH_POSITIONING,
    ProjectStage.EXPERIMENT_DESIGN,
    ProjectStage.EXPERIMENT_EXECUTION_EXTERNAL,
    ProjectStage.RESULT_ANALYSIS,
    ProjectStage.CONCLUSION_VALIDATION,
    ProjectStage.ACADEMIC_OUTPUT,
    ProjectStage.ARCHIVED,
)


def _stage_rank(stage: ProjectStage) -> int:
    return _STAGE_ORDER.index(stage)


def _suggested_agent(stage: ProjectStage | None) -> str | None:
    if stage in {None, ProjectStage.NEW, ProjectStage.LITERATURE_REVIEW, ProjectStage.RESEARCH_POSITIONING}:
        return "AG01"
    if stage is ProjectStage.EXPERIMENT_DESIGN:
        return "AG02"
    if stage in {ProjectStage.EXPERIMENT_EXECUTION_EXTERNAL, ProjectStage.RESULT_ANALYSIS}:
        return "AG03"
    if stage in {ProjectStage.CONCLUSION_VALIDATION, ProjectStage.ACADEMIC_OUTPUT}:
        return "AG04"
    return None
