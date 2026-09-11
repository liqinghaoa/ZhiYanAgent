"""Offline fixed-template tests for AG01--AG04 request preparation."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.persistence.repositories import FormalProjectObject
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.api.dependencies import (
    create_ag01_client_lease_factory,
    create_demo_agent_client_lease_factory,
)
from app.core.config import Settings
from app.services.demo_agents import (
    AG01_GOLDEN_CALLER,
    AG01_GOLDEN_CONTEXT_SNAPSHOT,
    AG01_GOLDEN_RESEARCH_BACKGROUND,
    AG01_GOLDEN_RESEARCH_TOPIC,
    AG01_GOLDEN_SOURCE_DOI,
    AG01_GOLDEN_SOURCE_TITLE,
    AG01_GOLDEN_SOURCE_URL,
    AG01_GOLDEN_USER_QUERY,
    DemoPrerequisiteError,
    build_demo_agent_request,
    build_linked_demo_agent_request,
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
    if agent_key == "ag01":
        assert request.context_snapshot == AG01_GOLDEN_CONTEXT_SNAPSHOT
    else:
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
        ("ag02", "AG02_ExperimentDesign_DEV_v0.2"),
        ("ag03", "AG03_ResultValidation_DEV_v0.2"),
        ("ag04", "AG04_AcademicOutput_DEV_v0.2"),
    ],
)
def test_demo_agent_bot_id_matches_its_agent_configuration_filename(
    agent_key: str,
    bot_id: str,
) -> None:
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None
    assert spec.bot_id == bot_id


def test_fixed_demos_use_the_streaming_workflow_client() -> None:
    settings = Settings(
        _env_file=None,
        XINGCHEN_WORKFLOW_API_BASE="https://mock.invalid/workflow/v1/chat/completions",
        XINGCHEN_API_KEY="mock-key",
        XINGCHEN_API_SECRET="mock-secret",
        AG01_FLOW_ID="mock-ag01-flow",
        AG02_FLOW_ID="mock-ag02-flow",
        AG03_FLOW_ID="mock-ag03-flow",
    )
    factory = create_demo_agent_client_lease_factory(settings)
    ag01_spec = get_demo_agent_spec("ag01")
    ag02_spec = get_demo_agent_spec("ag02")
    ag03_spec = get_demo_agent_spec("ag03")
    ag04_spec = get_demo_agent_spec("ag04")
    assert ag01_spec is not None
    assert ag02_spec is not None
    assert ag03_spec is not None
    assert ag04_spec is not None

    ag01_client, ag01_close = factory(ag01_spec)
    ag02_client, ag02_close = factory(ag02_spec)
    ag03_client, ag03_close = factory(ag03_spec)
    ag04_client, ag04_close = factory(ag04_spec)
    try:
        assert ag01_client._config.use_streaming_workflow_api is True
        assert ag01_client._config.use_async_workflow_api is False
        assert ag01_client._config.workflow_uid is None
        assert ag02_client._config.use_streaming_workflow_api is True
        assert ag02_client._config.workflow_uid == "AG00_Zhiyan_Main"
        assert ag03_client._config.use_streaming_workflow_api is True
        assert ag03_client._config.workflow_uid == "AG00_Zhiyan_Main"
        assert ag04_client._config.use_streaming_workflow_api is True
        assert ag04_client._config.use_async_workflow_api is False
        assert ag04_client._config.workflow_uid == "AG00_Zhiyan_Main"
    finally:
        if ag01_close is not None:
            ag01_close()
        if ag02_close is not None:
            ag02_close()
        if ag03_close is not None:
            ag03_close()
        if ag04_close is not None:
            ag04_close()


def test_normal_ag01_web_client_uses_the_verified_streaming_transport() -> None:
    settings = Settings(
        _env_file=None,
        XINGCHEN_WORKFLOW_API_BASE="https://mock.invalid/workflow/v1/chat/completions",
        XINGCHEN_API_KEY="mock-key",
        XINGCHEN_API_SECRET="mock-secret",
        AG01_FLOW_ID="mock-ag01-flow",
    )
    client, close_client = create_ag01_client_lease_factory(settings)()
    try:
        assert client._config.use_streaming_workflow_api is True
        assert client._config.use_async_workflow_api is False
        assert client._config.bot_id == "AG01_ResearchInsight_DEV"
    finally:
        if close_client is not None:
            close_client()


def test_ag01_web_template_requests_all_minimum_display_outputs_from_one_open_full_text(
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
    assert AG01_GOLDEN_SOURCE_TITLE == (
        "A hybrid CNN-Transformer network integrating multiscale spatially "
        "detailed features for medical image segmentation"
    )
    assert AG01_GOLDEN_SOURCE_DOI == "10.1371/journal.pone.0345549"
    assert AG01_GOLDEN_SOURCE_URL == (
        "https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0345549"
    )
    assert request.context_snapshot == AG01_GOLDEN_CONTEXT_SNAPSHOT
    assert request.payload["requested_tasks"] == [
        "literature_evidence",
        "method_comparison",
        "research_gap",
        "candidate_innovations",
    ]
    assert request.payload["existing_ideas"] == []
    assert request.payload["knowledge_base_scope"] == []
    assert request.payload["uploaded_document_refs"] == []
    assert request.requested_output.formats == ["json"]
    assert request.caller.model_dump() == AG01_GOLDEN_CALLER
    assert request.user_query == AG01_GOLDEN_USER_QUERY
    assert request.payload["research_topic"] == AG01_GOLDEN_RESEARCH_TOPIC
    assert request.payload["research_background"] == AG01_GOLDEN_RESEARCH_BACKGROUND
    assert all("不得生成CandidateInnovation" not in item for item in request.payload["research_constraints"])
    assert "研究问题最多一个" not in request.payload["research_constraints"]
    assert any("pending_user" in item for item in request.payload["research_constraints"])
    assert request.payload["focus_questions"] == [
        "该来源报告了哪些医学图像分割任务、数据集、模型构成与结果？",
        "该来源中的 CNN-Transformer 混合模型与文中明确点名的基线方法如何比较？",
        "在该单一来源的证据边界内，哪些比较或证据覆盖仍不足？",
        "基于这些受限证据，可提出哪些待后续验证的候选创新方向？",
    ]
    assert "候选创新" in request.user_query
    assert "命名基线" in request.user_query


def test_linked_ag02_template_uses_only_confirmed_upstream_objects(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag02")
    assert spec is not None
    now = datetime.now(timezone.utc)
    innovation = FormalProjectObject(
        object_id="INN-LINKED-0001",
        object_collection="candidate_innovations",
        object_type="CandidateInnovation",
        object_status="user_confirmed",
        confirmation_status="user_confirmed",
        object_version=1,
        content_nature="agent_suggestion",
        source_agent="AG01_ResearchInsight",
        source_agent_version="0.2.0-dev",
        schema_version="1.0.0",
        created_at=now,
        updated_at=now,
        object_json={
            "innovation_id": "INN-LINKED-0001",
            "title": "受控比较框架",
            "object_status": "user_confirmed",
            "confirmation_status": "user_confirmed",
        },
    )
    request = build_linked_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        [innovation],
        session_id="linked-demo-session",
    )
    assert request.payload["selected_innovation_ids"] == ["INN-LINKED-0001"]
    assert request.context_snapshot["selected_object_refs"]["innovation_ids"] == ["INN-LINKED-0001"]
    assert request.context_snapshot["relevant_objects"]["candidate_innovations"][0]["innovation_id"] == "INN-LINKED-0001"
    assert request.payload["dataset_conditions"]["data_status"] == "deidentified_demo_only"


def test_linked_ag02_template_scopes_multiple_questions_to_one_comparison_question(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag02")
    assert spec is not None
    now = datetime.now(timezone.utc)

    def research_question(object_id: str, question: str) -> FormalProjectObject:
        return FormalProjectObject(
            object_id=object_id,
            object_collection="research_questions",
            object_type="ResearchQuestion",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            object_version=1,
            content_nature="cross_source_inference",
            source_agent="AG01_ResearchInsight",
            source_agent_version="0.2.0-dev",
            schema_version="1.0.0",
            created_at=now,
            updated_at=now,
            object_json={"research_question_id": object_id, "question": question},
        )

    innovation = FormalProjectObject(
        object_id="INN-LINKED-0002",
        object_collection="candidate_innovations",
        object_type="CandidateInnovation",
        object_status="user_confirmed",
        confirmation_status="user_confirmed",
        object_version=1,
        content_nature="agent_suggestion",
        source_agent="AG01_ResearchInsight",
        source_agent_version="0.2.0-dev",
        schema_version="1.0.0",
        created_at=now,
        updated_at=now,
        object_json={"innovation_id": "INN-LINKED-0002"},
    )
    request = build_linked_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        [
            research_question("RQ-01-01", "当前来源报告了哪些任务和结果？"),
            research_question("RQ-01-02", "模型结构包含哪些模块？"),
            research_question("RQ-01-03", "在统一条件下比较两种方法的实验结果如何？"),
            research_question("RQ-01-04", "哪些证据覆盖仍然不足？"),
            innovation,
        ],
        session_id="linked-ag02-focused-session",
    )

    assert request.context_snapshot["selected_object_refs"]["research_question_ids"] == ["RQ-01-03"]
    assert request.payload["selected_research_question_ids"] == ["RQ-01-03"]
    assert len(request.context_snapshot["relevant_objects"]["research_questions"]) == 1


def test_linked_ag03_demo_result_projection_matches_workflow_row_contract(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag03")
    assert spec is not None
    now = datetime.now(timezone.utc)

    def formal(object_id: str, collection: str, object_type: str, object_json: dict) -> FormalProjectObject:
        return FormalProjectObject(
            object_id=object_id,
            object_collection=collection,
            object_type=object_type,
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            object_version=1,
            content_nature="user_confirmation",
            source_agent="AG00_Zhiyan_Main",
            source_agent_version="0.2.0-dev",
            schema_version="1.0.0",
            created_at=now,
            updated_at=now,
            object_json=object_json,
        )

    request = build_linked_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        [
            formal("HYP-AG03-0001", "hypotheses", "ResearchHypothesis", {"hypothesis_id": "HYP-AG03-0001"}),
            formal(
                "PLAN-AG03-0001",
                "experiment_plans",
                "ExperimentPlan",
                {"experiment_plan_id": "PLAN-AG03-0001", "experiments": [{"experiment_id": "EXP-AG03-0002", "experiment_type": "official_comparison"}]},
            ),
            formal("MET-AG03-0001", "evaluation_metrics", "EvaluationMetric", {"metric_id": "MET-AG03-0001"}),
            formal(
                "RES-AG03-0001",
                "results",
                "Result",
                {"result_id": "RES-AG03-0001", "group_a_mean": 0.84, "group_b_mean": 0.81, "demo_only": True},
            ),
        ],
        session_id="linked-ag03-demo-session",
    )
    result = request.payload["structured_results"][0]
    assert result["experiment_id"] == "EXP-AG03-0002"
    assert result["metric_id"] == "MET-AG03-0001"
    assert result["value"] == 0.84
    assert result["value_source"] == "group_a_mean"
    assert result["demo_only"] is True


def test_linked_ag03_golden_fixture_expands_to_24_case_level_rows(
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec("ag03")
    assert spec is not None
    now = datetime.now(timezone.utc)

    def formal(object_id: str, collection: str, object_type: str, object_json: dict) -> FormalProjectObject:
        return FormalProjectObject(
            object_id=object_id,
            object_collection=collection,
            object_type=object_type,
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            object_version=1,
            content_nature="user_confirmation",
            source_agent="AG00_Zhiyan_Main",
            source_agent_version="0.2.0-dev",
            schema_version="1.0.0",
            created_at=now,
            updated_at=now,
            object_json=object_json,
        )

    request = build_linked_demo_agent_request(
        spec,
        project_context,
        context_snapshot,
        [
            formal("HYP-AG03-0001", "hypotheses", "ResearchHypothesis", {"hypothesis_id": "HYP-AG03-0001"}),
            formal("PLAN-AG03-0001", "experiment_plans", "ExperimentPlan", {"experiment_plan_id": "PLAN-AG03-0001", "experiments": [{"experiment_id": "EXP-0001"}, {"experiment_id": "EXP-0002"}, {"experiment_id": "EXP-0003"}]}),
            formal("MET-AG03-0001", "evaluation_metrics", "EvaluationMetric", {"metric_id": "MET-AG03-0001"}),
            formal("RES-DEMO-AG03-001", "results", "Result", {"result_id": "RES-DEMO-AG03-001", "group_a_mean": 0.84, "group_b_mean": 0.81, "demo_only": True}),
        ],
        session_id="linked-ag03-golden-session",
    )
    rows = request.payload["structured_results"]
    assert len(rows) == 24
    assert {row["experiment_id"] for row in rows} == {"EXP-0001", "EXP-0002", "EXP-0003"}
    assert all({"result_id", "experiment_id", "metric_id", "value", "case_id", "demo_only"}.issubset(row) for row in rows)
    assert all(row["demo_only"] is True for row in rows)


@pytest.mark.parametrize("agent_key", ["ag03", "ag04"])
def test_linked_later_agents_require_confirmed_upstream_objects(
    agent_key: str,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
) -> None:
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None
    with pytest.raises(DemoPrerequisiteError) as error:
        build_linked_demo_agent_request(
            spec,
            project_context,
            context_snapshot,
            [],
            session_id="linked-demo-session",
        )
    assert error.value.missing_collections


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
        "required_outputs": [
            "outline",
            "section_draft",
            "figure_captions",
            "citation_audit",
            "faithfulness_report",
        ],
    }
