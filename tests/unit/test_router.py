"""Offline tests for the pure, deterministic P3-1 AG00 Router policy."""

from __future__ import annotations

import inspect

import pytest

from app.schemas.enums import TaskType
from app.schemas.router import RoutingInput
from app.services import router as router_module
from app.services.router import DeterministicRouter


@pytest.fixture
def router() -> DeterministicRouter:
    return DeterministicRouter()


def research_insight_input(**changes: object) -> RoutingInput:
    values: dict[str, object] = {
        "task_type": "research_insight",
        "project_id": "PRJ-ROUTER-0001",
        "project_stage": "research_positioning",
        "research_topic": "脱敏研究主题",
        "research_background": "脱敏研究背景",
        "has_parseable_document": False,
        "requested_tasks": ["research_gap"],
    }
    values.update(changes)
    return RoutingInput.model_validate(values)


def test_complete_research_insight_is_ready_without_constructing_request_json(router: DeterministicRouter) -> None:
    decision = router.decide(research_insight_input())

    assert decision.detected_task_type is TaskType.RESEARCH_INSIGHT
    assert decision.detected_project_stage is not None
    assert decision.detected_project_stage.value == "research_positioning"
    assert decision.required_fields_complete is True
    assert decision.missing_fields == []
    assert decision.route_target.value == "AG01_ResearchInsight"
    assert decision.decision_status.value == "ready"
    assert decision.errors == []
    assert decision.request_json is None


@pytest.mark.parametrize(
    ("changes", "expected_missing"),
    [
        ({"project_id": None}, ["project_id"]),
        ({"research_topic": "  "}, ["payload.research_topic"]),
        (
            {"research_background": None, "has_parseable_document": False},
            ["payload.research_background_or_document"],
        ),
        ({"requested_tasks": []}, ["payload.requested_tasks"]),
    ],
)
def test_research_insight_missing_fields_use_exact_contract_paths(
    router: DeterministicRouter, changes: dict[str, object], expected_missing: list[str]
) -> None:
    decision = router.decide(research_insight_input(**changes))

    assert decision.required_fields_complete is False
    assert decision.route_target.value == "NEED_USER_INPUT"
    assert decision.decision_status.value == "need_user_input"
    assert decision.missing_fields == expected_missing
    assert decision.request_json is None


def test_parseable_document_satisfies_research_background_requirement(router: DeterministicRouter) -> None:
    decision = router.decide(
        research_insight_input(research_background=None, has_parseable_document=True)
    )

    assert decision.required_fields_complete is True
    assert decision.route_target.value == "AG01_ResearchInsight"


@pytest.mark.parametrize(
    ("task_type", "route_target", "agent"),
    [
        ("experiment_design", "AG02_ExperimentDesign", "AG02"),
        ("result_validation", "AG03_ResultValidation", "AG03"),
        ("academic_output", "AG04_AcademicOutput", "AG04"),
    ],
)
def test_projectless_specialist_agents_route_to_the_published_workflows(
    router: DeterministicRouter, task_type: str, route_target: str, agent: str
) -> None:
    decision = router.decide(RoutingInput(task_type=task_type))

    assert decision.required_fields_complete is True
    assert decision.route_target.value == route_target
    assert decision.decision_status.value == "ready"
    assert decision.suggested_next_agent == agent
    assert decision.errors == []
    assert decision.request_json is None


@pytest.mark.parametrize(
    ("task_type", "project_stage", "expected_agent"),
    [
        ("experiment_design", "new", "AG01"),
        ("result_validation", "experiment_design", "AG02"),
        ("academic_output", "result_analysis", "AG03"),
    ],
)
def test_project_stage_gate_blocks_agents_that_are_ahead_of_the_project(
    router: DeterministicRouter,
    task_type: str,
    project_stage: str,
    expected_agent: str,
) -> None:
    decision = router.decide(
        RoutingInput(task_type=task_type, project_id="PRJ-ROUTER-GATE", project_stage=project_stage)
    )

    assert decision.required_fields_complete is False
    assert decision.route_target.value == "NEED_USER_INPUT"
    assert decision.decision_status.value == "blocked"
    assert decision.suggested_next_agent == expected_agent
    assert decision.errors[0].error_code.value == "E501_OUT_OF_SCOPE"


@pytest.mark.parametrize(
    ("task_type", "project_stage", "route_target"),
    [
        ("experiment_design", "research_positioning", "AG02_ExperimentDesign"),
        ("result_validation", "experiment_execution_external", "AG03_ResultValidation"),
        ("academic_output", "conclusion_validation", "AG04_AcademicOutput"),
    ],
)
def test_project_stage_gate_allows_the_next_valid_specialist(
    router: DeterministicRouter,
    task_type: str,
    project_stage: str,
    route_target: str,
) -> None:
    decision = router.decide(
        RoutingInput(task_type=task_type, project_id="PRJ-ROUTER-GATE", project_stage=project_stage)
    )

    assert decision.required_fields_complete is True
    assert decision.route_target.value == route_target
    assert decision.decision_status.value == "ready"


def test_project_review_requires_only_project_id_and_never_reads_projectmemory(router: DeterministicRouter) -> None:
    ready = router.decide(RoutingInput(task_type="project_review", project_id="PRJ-ROUTER-REVIEW"))
    missing = router.decide(RoutingInput(task_type="project_review"))

    assert ready.required_fields_complete is True
    assert ready.route_target.value == "PROJECT_MEMORY_REVIEW"
    assert ready.decision_status.value == "ready"
    assert missing.required_fields_complete is False
    assert missing.route_target.value == "NEED_USER_INPUT"
    assert missing.missing_fields == ["project_id"]


def test_unknown_task_requires_user_input_without_guessing(router: DeterministicRouter) -> None:
    decision = router.decide(RoutingInput(task_type="unknown"))

    assert decision.route_target.value == "NEED_USER_INPUT"
    assert decision.decision_status.value == "need_user_input"
    assert decision.errors[0].error_code.value == "E103_UNSUPPORTED_TASK_TYPE"
    assert decision.request_json is None


def test_router_module_has_no_config_repository_or_network_dependency_and_output_has_no_sensitive_fields(
    router: DeterministicRouter,
) -> None:
    module_source = inspect.getsource(router_module)
    assert "app.core.config" not in module_source
    assert "app.persistence" not in module_source
    assert "httpx" not in module_source
    assert "requests" not in module_source

    output = router.decide(research_insight_input()).model_dump(mode="json")
    forbidden_names = {"api", "key", "secret", "token", "database_url", "authorization", "env"}
    assert forbidden_names.isdisjoint(output)
