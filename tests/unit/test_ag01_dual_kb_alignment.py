"""AG01 v2.1 keeps KB01 authority and KB03 paper retrieval separate."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
EXPORT_PATH = ROOT / "docs" / "Agent" / "AG01_ResearchInsight_DEV_v2.1.yml"


def _document() -> dict:
    return yaml.safe_load(EXPORT_PATH.read_text(encoding="utf-8"))


def _node(document: dict, label: str) -> dict:
    return next(
        item
        for item in document["flowData"]["nodes"]
        if item.get("data", {}).get("label") == label
    )


def test_ag01_export_has_separate_kb01_and_kb03_nodes() -> None:
    document = _document()
    assert document["flowMeta"]["name"] == EXPORT_PATH.stem
    kb01 = _node(document, "N41B_RETRIEVE_KB01_LITERATURE")
    kb03 = _node(document, "N41D_RETRIEVE_KB03_PAPERS")
    assert [item["name"] for item in kb01["data"]["nodeParam"]["repoList"]] == [
        "KB01_Auth_DEV_v01"
    ]
    assert len(kb03["data"]["nodeParam"]["repoId"]) == 1
    assert [item["name"] for item in kb03["data"]["nodeParam"]["repoList"]] == [
        "KB03_Paper_DEV_v01"
    ]


def test_ag01_kb03_query_and_downstream_contract_are_explicit() -> None:
    document = _document()
    query_node = _node(document, "N41C_BUILD_KB03_QUERY")
    ast.parse(query_node["data"]["nodeParam"]["code"])
    assert [item["name"] for item in query_node["data"]["outputs"]] == ["kb03_query"]
    for label in (
        "N42_BUILD_CLAIMS_AND_METHOD_COMPARISON",
        "N43_BUILD_RESEARCH_STATUS_AND_LIMITATIONS",
        "N44_BUILD_RESEARCH_GAP_CANDIDATES",
    ):
        node = _node(document, label)
        names = [item["name"] for item in node["data"]["inputs"]]
        assert names.count("kb01_results") == 1
        assert names.count("kb03_results") == 1
        assert "{{kb03_results}}" in node["data"]["nodeParam"]["template"]


def test_ag01_kb_nodes_are_serial_and_legacy_response_version_is_gone() -> None:
    raw = EXPORT_PATH.read_text(encoding="utf-8")
    document = yaml.safe_load(raw)
    ids = {
        node["data"]["label"]: node["id"]
        for node in document["flowData"]["nodes"]
        if node.get("data", {}).get("label")
    }
    pairs = {(edge["source"], edge["target"]) for edge in document["flowData"]["edges"]}
    expected_chain = (
        "N41A_BUILD_KB01_QUERY",
        "N41B_RETRIEVE_KB01_LITERATURE",
        "N41C_BUILD_KB03_QUERY",
        "N41D_RETRIEVE_KB03_PAPERS",
        "N42_BUILD_CLAIMS_AND_METHOD_COMPARISON",
    )
    for source, target in zip(expected_chain, expected_chain[1:]):
        assert (ids[source], ids[target]) in pairs
    assert "0.1.0-dev" not in raw


def test_ag01_bounded_dynamic_path_emits_one_search_and_verification_task() -> None:
    document = _document()
    dynamic_code = _node(
        document, "N25A_PREPARE_DYNAMIC_SEARCH_TASKS"
    )["data"]["nodeParam"]["code"]
    verification_code = _node(
        document, "N30_PREPARE_CANDIDATE_VERIFICATION_TASKS"
    )["data"]["nodeParam"]["code"]
    ast.parse(dynamic_code)
    ast.parse(verification_code)

    dynamic_namespace: dict[str, object] = {}
    exec(dynamic_code, dynamic_namespace)
    acquisition = {
        "acquisition_request_id": "EACQ-TEST-001",
        "pipeline_target": "method_comparison",
        "evidence_acquisition_mode": "dynamic_retrieval_required",
        "source_plan": {
            "dynamic_literature": {
                "enabled": True,
                "can_create_evidence_directly": False,
            }
        },
        "current_stage_boundary": {"retrieval_executed": False},
        "retrieval_queries": [
            {
                "query_id": "Q-01",
                "query_en": "medical image segmentation transformer",
                "query_zh": "医学图像分割 Transformer",
                "target_question_ids": ["RQ-01"],
                "source_scope": "dynamic_literature",
            },
            {
                "query_id": "Q-02",
                "query_en": "medical image segmentation baseline",
                "query_zh": "医学图像分割基线",
                "target_question_ids": ["RQ-02"],
                "source_scope": "dynamic_literature",
            },
        ],
    }
    dynamic_result = dynamic_namespace["main"](
        acq_request_json=__import__("json").dumps(acquisition),
        expected_acq_id="EACQ-TEST-001",
        expected_target="method_comparison",
        expected_mode="dynamic_retrieval_required",
    )
    assert dynamic_result["search_task_plan_ok"] is True
    assert dynamic_result["search_task_count"] == 1
    assert dynamic_result["english_task_count"] == 1
    assert dynamic_result["chinese_task_count"] == 0
    assert "W603_BOUNDED_DEMO_QUERY_LIMIT" in dynamic_result["validation_warnings_json"]

    verification_namespace: dict[str, object] = {}
    exec(verification_code, verification_namespace)
    verification_result = verification_namespace["main"](
        clean_candidate_json=__import__("json").dumps(
            {
                "candidate_count": 2,
                "candidate_sources": [
                    {
                        "candidate_id": "SRC-CAND-01",
                        "title": "First",
                        "url": "https://example.org/first",
                        "verification_status": "candidate_unverified",
                    },
                    {
                        "candidate_id": "SRC-CAND-02",
                        "title": "Second",
                        "url": "https://example.org/second",
                        "verification_status": "candidate_unverified",
                    },
                ],
            }
        ),
        expected_acq_id="EACQ-TEST-001",
        candidate_quality="usable",
    )
    assert verification_result["verify_plan_ok"] is False
    assert verification_result["verify_task_count"] == 2
    assert "上限1" in verification_result["errors_json"]
