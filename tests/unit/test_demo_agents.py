"""Offline fixed-template tests for AG01--AG04 request preparation."""

from __future__ import annotations

import pytest

from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.api.dependencies import create_demo_agent_client_lease_factory
from app.core.config import Settings
from app.services.demo_agents import (
    AG01_GOLDEN_SOURCE_DOI,
    AG01_GOLDEN_SOURCE_TITLE,
    AG01_GOLDEN_SOURCE_URL,
    build_demo_agent_request,
    get_demo_agent_spec,
)


@pytest.fixture
def project_context() -> ResearchProjectContext:
    return ResearchProjectContext.model_validate(
        {
            "schema_version": "1.0.0",
            "project_id": "PRJ-DEMO-TEMPLATE-001",
            "project_version": 3,
            "project_name": "固定 Demo 项目",
            "owner_display_name": "测试用户",
            "research_domain": [],
            "project_stage": "research_positioning",
            "project_status": "active",
            "created_at": "2026-09-01T00:00:00+00:00",
            "updated_at": "2026-09-01T00:00:00+00:00",
            "research_topic": "脱敏固定 Demo",
            "research_background": "用于离线模板合同检查。",
            "research_objective": None,
            "research_constraints": ["人工复核"],
            "privacy": {"contains_sensitive_data": False, "deidentification_confirmed": True, "blocked_fields": []},
        }
    )


@pytest.fixture
def context_snapshot() -> ProjectContextSnapshot:
    return ProjectContextSnapshot(
        project_id="PRJ-DEMO-TEMPLATE-001",
        project_version=3,
        project_stage="research_positioning",
        research_topic="脱敏固定 Demo",
        research_background_summary="用于离线模板合同检查。",
    )


@pytest.mark.parametrize("agent_key", ["ag01", "ag02", "ag03", "ag04"])
def test_fixed_template_builds_a_correlated_public_request_without_writes(
    agent_key: str,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None

    request = build_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        session_id="demo-template-session",
    )

    assert request.project_id == project_context.project_id
    assert request.base_project_version == project_context.project_version
    assert request.task_type is spec.task_type
    assert request.context_snapshot["project_stage"] == spec.project_stage.value
    assert request.payload
    assert request.input_files == []
    assert request.request_id.startswith(f"REQ-DEMO-{agent_key.upper()}-")
    assert request.trace_id.startswith(f"TRC-DEMO-{agent_key.upper()}-")


def test_unknown_demo_agent_is_not_inferred() -> None:
    assert get_demo_agent_spec("AG02") is None


@pytest.mark.parametrize(
    ("agent_key", "bot_id"),
    [
        ("ag01", "AG01_ResearchInsight_DEV"),
        ("ag02", "AG02_ExperimentDesign_DEV_v0.1"),
        ("ag03", "AG03_ResultValidation_DEV_v0.1"),
        ("ag04", "AG04_AcademicOutput"),
    ],
)
def test_demo_agent_bot_id_matches_its_agent_configuration_filename(
    agent_key: str,
    bot_id: str,
) -> None:
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None
    assert spec.bot_id == bot_id


def test_only_ag01_fixed_demo_uses_the_streaming_workflow_client() -> None:
    settings = Settings(
        _env_file=None,
        XINGCHEN_WORKFLOW_API_BASE="https://mock.invalid/workflow/v1/chat/completions",
        XINGCHEN_API_KEY="mock-key",
        XINGCHEN_API_SECRET="mock-secret",
        AG01_FLOW_ID="mock-ag01-flow",
        AG02_FLOW_ID="mock-ag02-flow",
    )
    factory = create_demo_agent_client_lease_factory(settings)
    ag01_spec = get_demo_agent_spec("ag01")
    ag02_spec = get_demo_agent_spec("ag02")
    assert ag01_spec is not None
    assert ag02_spec is not None

    ag01_client, ag01_close = factory(ag01_spec)
    ag02_client, ag02_close = factory(ag02_spec)
    try:
        assert ag01_client._config.use_streaming_workflow_api is True
        assert ag01_client._config.use_async_workflow_api is False
        assert ag02_client._config.use_streaming_workflow_api is False
    finally:
        if ag01_close is not None:
            ag01_close()
        if ag02_close is not None:
            ag02_close()


def test_ag01_web_template_matches_the_gate_proven_research_gap_business_shape(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag01")
    assert spec is not None

    request = build_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        session_id="demo-template-session",
    )

    assert AG01_GOLDEN_SOURCE_TITLE in request.user_query
    assert AG01_GOLDEN_SOURCE_DOI in request.user_query
    assert AG01_GOLDEN_SOURCE_URL in request.user_query
    assert request.context_snapshot["project_stage"] == "research_positioning"
    assert request.context_snapshot["selected_object_refs"] == {}
    assert request.context_snapshot["relevant_objects"] == {}
    assert request.context_snapshot["pending_confirmations"] == []
    assert request.payload["requested_tasks"] == ["research_gap"]
    assert request.payload["existing_ideas"] == []
    assert request.payload["knowledge_base_scope"] == []
    assert request.payload["uploaded_document_refs"] == []
    assert "不得生成CandidateInnovation" in request.payload["research_constraints"]
    assert AG01_GOLDEN_SOURCE_TITLE in request.context_snapshot["research_background_summary"]
    assert AG01_GOLDEN_SOURCE_DOI in request.context_snapshot["research_background_summary"]
    assert AG01_GOLDEN_SOURCE_URL in request.context_snapshot["research_background_summary"]
    assert AG01_GOLDEN_SOURCE_TITLE in request.payload["research_background"]
    assert AG01_GOLDEN_SOURCE_DOI in request.payload["focus_questions"][0]


def test_ag04_web_template_matches_the_gate_proven_business_shape(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag04")
    assert spec is not None

    request = build_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        session_id="demo-template-session",
    )

    assert request.user_query == "请基于用户已确认的虚构演示对象整理学术结果与讨论草稿结构。"
    assert request.context_snapshot["project_stage"] == "academic_output"
    assert request.context_snapshot["research_topic"] == "脱敏图像分割演示学术成果整理"
    assert request.context_snapshot["research_background_summary"] == "仅用于验证已发布工作流的虚构脱敏演示上下文。"
    assert request.context_snapshot["selected_object_refs"]["result_ids"] == []
    assert "results" not in request.context_snapshot["relevant_objects"]
    assert all(
        item["confirmation_status"] == "user_confirmed"
        for objects in request.context_snapshot["relevant_objects"].values()
        for item in objects
    )
    assert request.payload == {
        "target_material_type": "results_and_discussion",
        "target_language": "zh-CN",
        "target_style": "academic_concise",
        "source_object_ids": [
            "RQ-DEMO-AG04-001",
            "INN-DEMO-AG04-001",
            "PLAN-DEMO-AG04-001",
            "CON-DEMO-AG04-001",
        ],
        "allowed_source_statuses": [
            "user_confirmed",
            "expert_confirmed",
            "validated",
            "partially_supported",
        ],
        "citation_style": "placeholder",
        "required_outputs": ["outline", "section_draft", "figure_captions", "citation_audit"],
    }
