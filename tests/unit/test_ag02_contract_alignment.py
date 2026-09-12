"""AG02 local requests and the exported Xingchen workflow share one contract."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
EXPORT_PATH = ROOT / "docs" / "Agent" / "AG02_ExperimentDesign_DEV_v0.2.yml"


def _document() -> dict:
    return yaml.safe_load(EXPORT_PATH.read_text(encoding="utf-8"))


def _node(label: str) -> dict:
    return next(
        node
        for node in _document()["flowData"]["nodes"]
        if node["data"].get("label") == label
    )


def _node_namespace(label: str) -> dict[str, object]:
    namespace: dict[str, object] = {}
    code = _node(label)["data"]["nodeParam"]["code"]
    exec(compile(ast.parse(code), f"ag02-{label}", "exec"), namespace)
    return namespace


def _node_main(label: str):
    return _node_namespace(label)["main"]


def _request(**payload_overrides: object) -> dict:
    payload = {
        "selected_research_question_ids": ["RQ-AG02-001"],
        "selected_innovation_ids": [],
        "research_question": "轻量化 Transformer 是否提高小样本肝脏分割性能？",
        "dataset_conditions": {
            "sample_unit": "patient",
            "sample_size": 100,
            "split_constraints": ["病例级五折交叉验证"],
        },
        "existing_baselines": ["UNet", "nnU-Net"],
        "evaluation_metrics": ["Dice", "HD95"],
        "available_resources": ["单张24GB GPU", "训练不超过12小时"],
        "required_outputs": [
            "hypotheses",
            "experiment_matrix",
            "metrics",
            "statistical_plan",
            "implementation_checklist",
        ],
    }
    payload.update(payload_overrides)
    return {
        "schema_version": "1.0.0",
        "request_id": "REQ-AG02-001",
        "trace_id": "TRACE-AG02-001",
        "project_id": "PROJ-AG02-001",
        "base_project_version": 1,
        "task_type": "experiment_design",
        "user_query": "请设计可复现实验方案。",
        "context_snapshot": {
            "project_version": 1,
            "research_topic": "小样本医学图像分割",
            "relevant_objects": {
                "research_questions": [
                    {
                        "research_question_id": "RQ-AG02-001",
                        "question": "轻量化 Transformer 是否提高小样本肝脏分割性能？",
                        "confirmation_status": "user_confirmed",
                    }
                ]
            },
        },
        "payload": payload,
        "caller": {"agent_id": "AG00_Zhiyan_Main"},
        "created_at": "2026-09-08T00:00:00+00:00",
    }


def test_ag02_export_uses_v02_name_and_only_kb02() -> None:
    document = _document()
    assert document["flowMeta"]["name"] == "AG02_ExperimentDesign_DEV_v0.2"
    kb_nodes = [node for node in document["flowData"]["nodes"] if node["type"] == "知识库"]
    assert [node["data"]["label"] for node in kb_nodes] == ["N04_KB02_RETRIEVE"]
    repos = kb_nodes[0]["data"]["nodeParam"]["repos"]
    assert [repo["name"] for repo in repos] == ["KB02_Method_DEV_v01"]


def test_ag02_export_code_nodes_compile() -> None:
    for node in _document()["flowData"]["nodes"]:
        code = node["data"].get("nodeParam", {}).get("code")
        if isinstance(code, str):
            ast.parse(code, filename=node["data"].get("label", node["id"]))


def test_ag02_success_packager_scopes_memory_update_ids_to_request() -> None:
    make_update_id = _node_namespace("N12_PACKAGE_SUCCESS")["make_request_scoped_update_id"]
    first_request_ids = [make_update_id("REQ-AG02-FIRST", index) for index in range(1, 7)]
    second_request_ids = [make_update_id("REQ-AG02-SECOND", index) for index in range(1, 7)]

    assert len(set(first_request_ids)) == 6
    assert set(first_request_ids).isdisjoint(second_request_ids)
    assert all(value.startswith("UPD-AG02-") for value in first_request_ids)
    assert "UPD-AG02-0001" not in first_request_ids


def test_ag02_validator_accepts_complete_constraints_and_preserves_boundaries() -> None:
    result = _node_main("N02_PARSE_VALIDATE")(json.dumps(_request(), ensure_ascii=False))
    assert result["route"] == "success", result["errors_json"]
    context = json.loads(result["design_context_json"])
    assert context["existing_baselines"] == ["UNet", "nnU-Net"]
    assert context["evaluation_metrics"] == ["Dice", "HD95"]
    assert context["available_resources"] == ["单张24GB GPU", "训练不超过12小时"]
    assert context["content_boundaries"]["kb02_role"].startswith("科研方法建议")


def test_ag02_validator_rejects_empty_baselines_metrics_and_resources() -> None:
    result = _node_main("N02_PARSE_VALIDATE")(
        json.dumps(
            _request(existing_baselines=[], evaluation_metrics=[], available_resources=[]),
            ensure_ascii=False,
        )
    )
    assert result["route"] == "need_user_input"
    error_fields = {item["field"] for item in json.loads(result["errors_json"])}
    assert {
        "payload.existing_baselines",
        "payload.evaluation_metrics",
        "payload.available_resources",
    } <= error_fields
    question_fields = {item["field"] for item in json.loads(result["questions_json"])}
    assert error_fields <= question_fields


def test_ag02_kb02_query_contains_every_design_constraint() -> None:
    validated = _node_main("N02_PARSE_VALIDATE")(json.dumps(_request(), ensure_ascii=False))
    result = _node_main("N03_BUILD_KB_QUERY")(validated["design_context_json"])
    query = result["kb_query"]
    for expected in ("UNet", "nnU-Net", "Dice", "HD95", "单张24GB GPU", "训练不超过12小时"):
        assert expected in query
