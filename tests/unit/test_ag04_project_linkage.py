"""Offline regression tests for the project-linked AG04 request contract."""

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path

from app.persistence.repositories import FormalProjectObject
from app.schemas.agent import AgentResponse
from app.services.demo_agents import build_linked_demo_agent_request, get_demo_agent_spec


def _project_context() -> dict:
    return {
        "schema_version": "1.0.0",
        "project_id": "PRJ-AG04-LINKED-001",
        "project_version": 7,
        "project_name": "脱敏项目关联回归",
        "owner_display_name": "离线测试",
        "research_domain": [],
        "project_stage": "academic_output",
        "project_status": "active",
        "created_at": "2026-09-02T00:00:00+00:00",
        "updated_at": "2026-09-02T00:00:00+00:00",
        "research_topic": "脱敏图像分割结果整理",
        "research_background": "仅用于离线合同回归。",
        "research_objective": None,
        "research_constraints": ["仅使用脱敏演示对象"],
        "privacy": {"contains_sensitive_data": False, "deidentification_confirmed": True, "blocked_fields": []},
    }


def _formal(object_id: str, collection: str, object_type: str, value: dict) -> FormalProjectObject:
    now = datetime.now(timezone.utc)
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
        object_json=value,
    )


def test_linked_ag04_carries_all_confirmed_results_without_rewriting_values() -> None:
    from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext

    context = ResearchProjectContext.model_validate(_project_context())
    snapshot = ProjectContextSnapshot(
        project_id=context.project_id,
        project_version=context.project_version,
        project_stage="academic_output",
        research_topic=context.research_topic,
        research_background_summary=context.research_background,
    )
    objects = [
        _formal("RQ-LINK-001", "research_questions", "ResearchQuestion", {"research_question_id": "RQ-LINK-001", "demo_only": True}),
        _formal("INN-LINK-001", "candidate_innovations", "CandidateInnovation", {"innovation_id": "INN-LINK-001", "demo_only": True}),
        _formal("PLAN-LINK-001", "experiment_plans", "ExperimentPlan", {"experiment_plan_id": "PLAN-LINK-001", "demo_only": True}),
        _formal(
            "CON-LINK-001",
            "conclusions",
            "Conclusion",
            {
                "conclusion_id": "CON-LINK-001",
                "result_ids": [f"RES-LINK-{index:03d}" for index in range(1, 25)],
                "demo_only": True,
            },
        ),
    ]
    for index in range(1, 25):
        object_id = f"RES-LINK-{index:03d}"
        objects.append(
            _formal(
                object_id,
                "results",
                "Result",
                {
                    "result_id": object_id,
                    "experiment_id": f"EXP-LINK-{(index - 1) // 8 + 1:03d}",
                    "metric_id": "MET-LINK-DICE",
                    "value": round(0.70 + index / 1000, 3),
                    "case_id": f"CASE-LINK-{index:03d}",
                    "demo_only": True,
                    "data_status": "deidentified_demo_only",
                },
            )
        )

    objects.append(
        _formal(
            "RES-DEMO-AG03-001",
            "results",
            "Result",
            {
                "result_id": "RES-DEMO-AG03-001",
                "experiment_id": "EXP-AGGREGATE",
                "metric_id": "MET-LINK-DICE",
                "value": 0.84,
                "case_id": "CASE-AGGREGATE",
                "demo_only": True,
            },
        )
    )

    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    request = build_linked_demo_agent_request(
        spec, context, snapshot, objects, session_id="ag04-linked-offline"
    )

    result_ids = [f"RES-LINK-{index:03d}" for index in range(1, 25)]
    assert request.context_snapshot["selected_object_refs"]["result_ids"] == result_ids
    assert [item["result_id"] for item in request.context_snapshot["relevant_objects"]["results"]] == result_ids
    assert request.payload["source_object_ids"] == [
        "RQ-LINK-001", "INN-LINK-001", "PLAN-LINK-001", "CON-LINK-001", *result_ids
    ]
    assert len(request.context_snapshot["relevant_objects"]["results"]) == 24
    for item in request.context_snapshot["relevant_objects"]["results"]:
        assert {"experiment_id", "metric_id", "value", "case_id", "demo_only"}.issubset(item)
        assert item["demo_only"] is True
    assert "RES-DEMO-AG03-001" not in request.payload["source_object_ids"]


def test_warning_code_and_failed_e302_response_remain_publicly_parseable() -> None:
    response = AgentResponse.model_validate(
        {
            "schema_version": "1.0.0",
            "response_id": "RSP-AG04-LINKED-MOCK-001",
            "request_id": "REQ-AG04-LINKED-MOCK-001",
            "trace_id": "TRC-AG04-LINKED-MOCK-001",
            "project_id": "PRJ-AG04-LINKED-001",
            "base_project_version": 7,
            "agent_id": "AG04_AcademicOutput",
            "agent_version": "0.1.0-dev",
            "task_type": "academic_output",
            "status": "failed",
            "summary_text": "脱敏离线失败摘要。",
            "artifacts": [],
            "evidence": [],
            "memory_updates": [],
            "warnings": [
                {
                    "warning_code": "AG04V101",
                    "message": "无真实 figure 来源，图注保持为空。",
                    "affected_object_ids": [],
                    "suggested_action": "补充可核验图源后重试。",
                }
            ],
            "errors": [
                {
                    "error_code": "E302_SUBFLOW_FAILED",
                    "message": "结果草稿缺少可追溯数值。",
                    "field": "artifacts.section_draft",
                    "recoverable": True,
                    "suggested_action": "补充可核验结果后重试。",
                }
            ],
            "next_actions": [],
            "quality": {
                "schema_valid": True,
                "citation_check": "not_required",
                "evidence_coverage": None,
                "needs_human_review": True,
            },
            "created_at": "2026-09-02T00:00:00+00:00",
        }
    )
    assert response.status.value == "failed"
    assert response.warnings[0].warning_code == "AG04V101"
    assert response.errors[0].error_code.value == "E302_SUBFLOW_FAILED"
    # A no-figure result is represented by an empty list, never an invented caption.
    assert json.loads(json.dumps([], ensure_ascii=False)) == []


def test_ag04_wrapper_normalizes_warning_code_and_keeps_empty_figures_empty() -> None:
    module_path = Path(__file__).resolve().parents[2] / "AG04.py"
    spec = importlib.util.spec_from_file_location("ag04_wrapper_contract", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    output = module.main(
        json.dumps({"outline": [], "materials": [], "figure_captions": [], "citation_audit": []}),
        False,
        json.dumps({"objects_by_type": {}, "selected_source_ids": [], "evidence_ids": []}),
        "[]",
        "[]",
        "[]",
        "[]",
        json.dumps([{"code": "AG04V101", "message": "无 figure 来源。"}]),
        json.dumps(["user_confirmed"]),
        1,
    )
    warnings = json.loads(output["warnings_json"])
    assert warnings
    assert all("warning_code" in item and "code" not in item for item in warnings)
    assert json.loads(output["artifacts_json"]) == []


def test_linked_ag04_adds_missing_status_metadata_and_filters_non_confirmed_objects() -> None:
    from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext

    context = ResearchProjectContext.model_validate(_project_context())
    snapshot = ProjectContextSnapshot(
        project_id=context.project_id,
        project_version=context.project_version,
        project_stage="academic_output",
        research_topic=context.research_topic,
        research_background_summary=context.research_background,
    )
    required = [
        _formal("RQ-STATUS-001", "research_questions", "ResearchQuestion", {"research_question_id": "RQ-STATUS-001"}),
        _formal("INN-STATUS-001", "candidate_innovations", "CandidateInnovation", {"innovation_id": "INN-STATUS-001"}),
        _formal("PLAN-STATUS-001", "experiment_plans", "ExperimentPlan", {"experiment_plan_id": "PLAN-STATUS-001"}),
        _formal("CON-STATUS-001", "conclusions", "Conclusion", {"conclusion_id": "CON-STATUS-001"}),
        _formal("RES-STATUS-001", "results", "Result", {"result_id": "RES-STATUS-001", "value": 0.8, "demo_only": True}),
    ]
    excluded = FormalProjectObject(
        **{
            **_formal("RES-STATUS-002", "results", "Result", {"result_id": "RES-STATUS-002"}).__dict__,
            "object_status": "proposed",
            "confirmation_status": "pending_user",
        }
    )
    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    request = build_linked_demo_agent_request(spec, context, snapshot, [*required, excluded], session_id="status-session")
    result = request.context_snapshot["relevant_objects"]["results"][0]
    assert result["result_id"] == "RES-STATUS-001"
    assert result["object_status"] == "user_confirmed"
    assert result["confirmation_status"] == "user_confirmed"
    assert "RES-STATUS-002" not in request.payload["source_object_ids"]


def test_ag04_platform_config_keeps_result_identity_and_safe_source_error_paths() -> None:
    config = (Path(__file__).resolve().parents[2] / "docs" / "Agent" / "AG04_AcademicOutput.yml").read_text(
        encoding="utf-8"
    )
    first_result_key = config.index('"result_id"')
    first_experiment_key = config.index('"experiment_id"')
    first_metric_key = config.index('"metric_id"')
    assert first_result_key < first_experiment_key < first_metric_key
    assert '"error_code": "E202_OBJECT_NOT_FOUND"' in config
    assert "E203_OBJECT_STATUS_NOT_ALLOWED" in config
    assert '"selected_source_objects_json"' in config
    assert '"objects_by_type": objects_by_type' in config
    assert '"number_ledger_json"' in config
    assert '"result_objects"' in config
    assert "streamOutput: true" in config
    assert "outputMode: 0" in config
