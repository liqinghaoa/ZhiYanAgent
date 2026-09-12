"""AG03 request modes must agree with the exported Xingchen entry validator."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
import yaml

from app.services.demo_agents import (
    build_direct_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)


ROOT = Path(__file__).resolve().parents[2]


def _ag03_node_code() -> str:
    document = yaml.safe_load(
        (ROOT / "docs" / "Agent" / "AG03_ResultValidation_DEV_v0.2.yml").read_text(encoding="utf-8")
    )
    node = next(
        item
        for item in document["flowData"]["nodes"]
        if item["data"].get("label") == "N02_PARSE_VALIDATE"
    )
    return node["data"]["nodeParam"]["code"]


def _flow_node_code(label: str) -> str:
    document = yaml.safe_load(
        (ROOT / "docs" / "Agent" / "AG03_ResultValidation_DEV_v0.2.yml").read_text(encoding="utf-8")
    )
    node = next(
        item
        for item in document["flowData"]["nodes"]
        if item["data"].get("label") == label
    )
    return node["data"]["nodeParam"]["code"]


def _ag03_validator():
    scope: dict[str, object] = {}
    exec(compile(ast.parse(_ag03_node_code()), "ag03-validator", "exec"), scope)
    return scope["main"]


def _errors(result: dict) -> list[dict]:
    return json.loads(result["request_errors_json"])


def test_ag03_export_version_and_kb_boundary_are_consistent() -> None:
    export_path = ROOT / "docs" / "Agent" / "AG03_ResultValidation_DEV_v0.2.yml"
    raw = export_path.read_text(encoding="utf-8")
    document = yaml.safe_load(raw)
    assert document["flowMeta"]["name"] == "AG03_ResultValidation_DEV_v0.2"
    assert "0.1.0-dev" not in raw
    assert raw.count('"0.2.0-dev"') == 5
    kb_nodes = [
        node
        for node in document["flowData"]["nodes"]
        if node["data"].get("label", "").startswith("N05_KB")
    ]
    assert [node["data"]["label"] for node in kb_nodes] == ["N05_KB02_RETRIEVE"]
    repos = kb_nodes[0]["data"]["nodeParam"]["repos"]
    assert [repo["name"] for repo in repos] == ["KB02_Method_DEV_v01"]


def test_ag03_python_file_matches_the_exported_n02_validator() -> None:
    assert (ROOT / "AG03.py").read_text(encoding="utf-8").replace("\r\n", "\n") == _ag03_node_code().replace("\r\n", "\n")


@pytest.mark.parametrize("node_label", ["N08_VALIDATE_ANALYSIS", "N10_REVALIDATE_ANALYSIS"])
def test_descriptive_analysis_does_not_require_hypothesis_ids(node_label: str) -> None:
    namespace: dict[str, object] = {}
    exec(_flow_node_code(node_label), namespace)
    validate = namespace["main"]
    result = validate(
        json.dumps(
            {
                "result_interpretations": [],
                "model_comparisons": [],
                "ablation_findings": [],
                "statistical_interpretation": [],
                "conclusions": [
                    {
                        "hypothesis_ids": [],
                        "support_status": "partially_supported",
                        "result_ids": [],
                        "statistical_test_refs": [],
                    }
                ],
                "supplementary_experiments": [],
                "overinterpretation_checks": [],
                "limitations": [],
                "analysis_warnings": [],
            },
            ensure_ascii=False,
        ),
        "[]",
        '{"parsed_results": [], "statistical_tests": []}',
    )
    error_codes = {item["code"] for item in json.loads(result["validation_errors_json"])}
    assert "AG03V005" not in error_codes
    assert "AG03V016" not in error_codes


@pytest.mark.parametrize("node_label", ["N08_VALIDATE_ANALYSIS", "N10_REVALIDATE_ANALYSIS"])
def test_hypothesis_validation_still_requires_hypothesis_ids(node_label: str) -> None:
    namespace: dict[str, object] = {}
    exec(_flow_node_code(node_label), namespace)
    validate = namespace["main"]
    result = validate(
        '{"result_interpretations": [], "model_comparisons": [], "ablation_findings": [], "statistical_interpretation": [], "conclusions": [{"hypothesis_ids": [], "support_status": "partially_supported", "result_ids": [], "statistical_test_refs": []}], "supplementary_experiments": [], "overinterpretation_checks": [], "limitations": [], "analysis_warnings": []}',
        '[{"hypothesis_id": "HYP-001"}]',
        '{"parsed_results": [], "statistical_tests": []}',
    )
    error_codes = {item["code"] for item in json.loads(result["validation_errors_json"])}
    assert "AG03V005" in error_codes


def test_descriptive_ag03_request_has_no_hypothesis_or_plan_dependency() -> None:
    request = build_standalone_ag03_request(
        session_id="ag03-descriptive-test",
        user_query="汇总本次结果。",
        analysis_mode="descriptive",
        hypothesis=None,
        experiment_description=None,
        structured_results=[{"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72}],
    )

    result = _ag03_validator()(request.model_dump_json())

    assert request.payload["hypothesis_ids"] == []
    assert request.payload["experiment_plan_id"] == ""
    assert request.payload["requested_analyses"] == ["descriptive_summary"]
    assert result["request_status"] == "success", _errors(result)


def test_result_file_reference_must_exist_in_input_files() -> None:
    request = build_standalone_ag03_request(
        session_id="ag03-file-provenance-test",
        user_query="汇总本次结果。",
        analysis_mode="descriptive",
        hypothesis=None,
        experiment_description=None,
        structured_results=[{"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72}],
    ).model_dump(mode="json")
    request["payload"]["result_file_refs"] = ["FILE-NOT-PROVIDED"]

    result = _ag03_validator()(json.dumps(request, ensure_ascii=False, default=str))

    assert result["request_status"] == "need_user_input"
    assert any(item["error_code"] == "E202_OBJECT_NOT_FOUND" for item in _errors(result))


def test_result_file_reference_and_row_source_are_accepted_when_file_is_present() -> None:
    request = build_standalone_ag03_request(
        session_id="ag03-file-provenance-positive-test",
        user_query="汇总本次结果。",
        analysis_mode="descriptive",
        hypothesis=None,
        experiment_description=None,
        structured_results=[{"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72}],
    ).model_dump(mode="json")
    request["payload"]["result_file_refs"] = ["FILE-AG03-001"]
    request["payload"]["structured_results"][0]["source_file_id"] = "FILE-AG03-001"
    request["input_files"] = [
        {"file_id": "FILE-AG03-001", "privacy_level": "deidentified"}
    ]

    result = _ag03_validator()(json.dumps(request, ensure_ascii=False, default=str))

    assert result["request_status"] == "success", _errors(result)


def test_hypothesis_validation_maps_chat_fields_to_confirmed_temporary_context() -> None:
    spec = get_demo_agent_spec("ag03")
    assert spec is not None
    request = build_direct_agent_request(
        spec,
        user_query="请验证这个假设。",
        session_id="ag03-hypothesis-test",
        prepared_inputs={
            "analysis_mode": "hypothesis_validation",
            "hypothesis": "改进模型的 Dice 高于基线。",
            "experiment_plan": "在同一测试集上比较基线与改进模型。",
            "metrics": ["Dice"],
            "structured_results": [
                {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72},
                {"experiment_id": "enhanced", "metric_name": "Dice", "value": 0.79},
            ],
        },
    )

    result = _ag03_validator()(request.model_dump_json())

    assert request.payload["hypothesis_ids"]
    assert request.payload["experiment_plan_id"]
    assert request.payload["metric_ids"]
    assert request.payload["requested_analyses"] == ["descriptive_summary", "hypothesis_validation"]
    assert result["request_status"] == "success", _errors(result)


def test_selected_ag03_object_references_keep_their_existing_ids() -> None:
    spec = get_demo_agent_spec("ag03")
    assert spec is not None
    request = build_direct_agent_request(
        spec,
        user_query="验证已确认的实验结果。",
        session_id="ag03-selected-context-test",
        prepared_inputs={
            "analysis_mode": "hypothesis_validation",
            "structured_results": [
                {"experiment_id": "enhanced", "metric_id": "MET-001", "value": 0.79}
            ],
        },
        selected_context={
            "selected_object_refs": {
                "hypothesis_ids": ["HYP-001"],
                "experiment_plan_ids": ["PLAN-001"],
                "metric_ids": ["MET-001"],
                "result_ids": ["RES-001"],
            },
            "relevant_objects": {
                "hypotheses": [{"object_id": "HYP-001", "confirmation_status": "user_confirmed"}],
                "experiment_plans": [{"object_id": "PLAN-001", "confirmation_status": "user_confirmed"}],
                "evaluation_metrics": [{"object_id": "MET-001", "confirmation_status": "user_confirmed"}],
            },
        },
    )

    result = _ag03_validator()(request.model_dump_json())

    assert request.payload["hypothesis_ids"] == ["HYP-001"]
    assert request.payload["experiment_plan_id"] == "PLAN-001"
    assert request.payload["metric_ids"] == ["MET-001"]
    assert request.payload["structured_results"][0]["metric_id"] == "MET-001"
    assert result["request_status"] == "success", _errors(result)
