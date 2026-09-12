"""AG04 source-gating and faithfulness-report regressions."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import yaml

from app.schemas.enums import ArtifactType
from app.services.demo_agents import build_direct_agent_request, get_demo_agent_spec


ROOT = Path(__file__).resolve().parents[2]
EXPORT_PATH = ROOT / "docs" / "Agent" / "AG04_AcademicOutput_DEV_v0.2.yml"


def _document() -> dict:
    return yaml.safe_load(EXPORT_PATH.read_text(encoding="utf-8"))


def _node_main(label: str):
    node = next(
        item
        for item in _document()["flowData"]["nodes"]
        if item["data"].get("label") == label
    )
    scope: dict[str, object] = {}
    exec(compile(ast.parse(node["data"]["nodeParam"]["code"]), label, "exec"), scope)
    return scope["main"]


def _confirmed_request() -> dict:
    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    request = build_direct_agent_request(
        spec,
        user_query="请整理所选的已确认结果。",
        session_id="ag04-contract-test",
        selected_context={
            "selected_object_refs": {"result_ids": ["RES-AG04-001"]},
            "relevant_objects": {
                "results": [{
                    "result_id": "RES-AG04-001",
                    "value": 0.81,
                    "object_status": "validated",
                    "confirmation_status": "validated",
                }]
            },
        },
    )
    return request.model_dump(mode="json")


def _errors(result: dict) -> list[dict]:
    return json.loads(result["request_errors_json"])


def test_ag04_export_version_and_kb_boundary_are_consistent() -> None:
    raw = EXPORT_PATH.read_text(encoding="utf-8")
    document = _document()
    assert document["flowMeta"]["name"] == "AG04_AcademicOutput_DEV_v0.2"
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


def test_ag04_rejects_missing_or_unconfirmed_sources() -> None:
    validate = _node_main("N02_PARSE_VALIDATE")
    missing = _confirmed_request()
    missing["payload"]["source_object_ids"] = []
    missing["context_snapshot"]["relevant_objects"] = {}
    missing_result = validate(json.dumps(missing, ensure_ascii=False, default=str))
    assert missing_result["request_status"] == "need_user_input"
    assert _errors(missing_result)

    unconfirmed = _confirmed_request()
    source = unconfirmed["context_snapshot"]["relevant_objects"]["results"][0]
    source["object_status"] = "proposed"
    source["confirmation_status"] = "pending_user"
    unconfirmed_result = validate(json.dumps(unconfirmed, ensure_ascii=False, default=str))
    assert unconfirmed_result["request_status"] == "need_user_input"
    assert any(
        item["error_code"] == "E203_OBJECT_STATUS_NOT_ALLOWED"
        for item in _errors(unconfirmed_result)
    )


def test_ag04_accepts_confirmed_sources_and_requests_both_audits() -> None:
    request = _confirmed_request()
    result = _node_main("N02_PARSE_VALIDATE")(
        json.dumps(request, ensure_ascii=False, default=str)
    )
    assert "citation_audit" in request["payload"]["required_outputs"]
    assert "faithfulness_report" in request["payload"]["required_outputs"]
    assert result["request_status"] == "success", _errors(result)


def test_n11_deterministically_builds_a_traceable_faithfulness_report() -> None:
    final_draft = {
        "target_language": "zh-CN",
        "outline": [{
            "heading": "结果",
            "purpose": "整理已确认结论。",
            "source_object_ids": ["CON-AG04-001"],
            "evidence_ids": [],
        }],
        "materials": [{
            "material_type": "results_section_draft",
            "title": "结果草稿",
            "content": "已确认结果的 Dice 为 0.81。",
            "source_object_ids": ["CON-AG04-001"],
            "evidence_ids": [],
        }],
        "figure_captions": [],
        "table_captions": [],
        "citation_audit": [{
            "audit_id": "CIT-AUD-001",
            "citation_id": "CIT-001",
            "status": "pending_placeholder",
            "message": "引用仍需人工核验。",
        }],
        "terminology_audit": [],
        "generation_warnings": [],
    }
    source_bundle = {
        "selected_source_ids": ["CON-AG04-001"],
        "evidence_ids": [],
        "objects_by_type": {"evidence": []},
    }
    kb_context = [{
        "title": "写作规范",
        "content": "项目数值必须回溯到项目对象。",
        "score": 0.9,
    }]
    result = _node_main("N11_PUBLIC_SCHEMA_ADAPTER")(
        json.dumps(final_draft, ensure_ascii=False),
        "false",
        json.dumps(source_bundle, ensure_ascii=False),
        json.dumps(kb_context, ensure_ascii=False),
        "[]",
        "[]",
        "[]",
        "[]",
        json.dumps(["user_confirmed", "validated"]),
        1,
    )
    artifacts = json.loads(result["artifacts_json"])
    report_artifact = next(
        item for item in artifacts if item["artifact_type"] == "faithfulness_report"
    )
    report_material = report_artifact["structured_data"]["academic_material"]
    report = json.loads(report_material["content"])

    assert report["status"] == "warning"
    assert report["material_count"] == 3
    assert report["materials_with_source_count"] == 3
    assert report["unsupported_claim_count"] == 0
    assert report["unverified_citation_count"] == 1
    assert report["source_coverage"] == 1.0
    assert report["requires_human_review"] is True
    assert {item["check"] for item in report["checks"]} == {
        "confirmed_source_gate",
        "material_source_linkage",
        "citation_verification",
        "knowledge_base_boundary",
    }
    assert report_material["source_object_ids"] == ["CON-AG04-001"]
    assert ArtifactType(report_artifact["artifact_type"]) is ArtifactType.FAITHFULNESS_REPORT
    assert all(
        artifact["structured_data"]["academic_material"]["source_object_ids"]
        for artifact in artifacts
    )

    evidence = json.loads(result["evidence_json"])
    assert evidence[0]["evidence_level"] == "D_unverified"
    assert evidence[0]["supports_claim_ids"] == []
