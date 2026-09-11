"""Offline acceptance tests for the compact AG01 v3 Xingchen workflow."""

from __future__ import annotations

import ast
import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from app.schemas.agent import AgentResponse


ROOT = Path(__file__).resolve().parents[2]
EXPORT_PATH = ROOT / "docs" / "Agent" / "AG01_ResearchInsight_DEV_v3.0.yml"


def _document() -> dict:
    return yaml.safe_load(EXPORT_PATH.read_text(encoding="utf-8"))


def _node(document: dict, label: str) -> dict:
    return next(
        item
        for item in document["flowData"]["nodes"]
        if item.get("data", {}).get("label") == label
    )


def _main(document: dict, label: str):
    code = _node(document, label)["data"]["nodeParam"]["code"]
    namespace: dict[str, object] = {}
    exec(code, namespace)
    return namespace["main"]


def _request(*, with_upload: bool = True) -> dict:
    payload = {
        "user_input": "比较医学图像分割中CNN与Transformer混合模型的优势、局限和研究空白。",
        "research_topic": "医学图像分割中CNN-Transformer混合模型",
        "research_background": "面向小样本医学图像分割。",
        "requested_tasks": [
            "literature_evidence",
            "method_comparison",
            "research_gap",
            "candidate_innovations",
        ],
        "focus_questions": ["混合模型相对纯CNN基线的优势和局限是什么？"],
        "research_constraints": ["不得伪造来源"],
    }
    input_files = []
    if with_upload:
        input_files = [
            {
                "file_id": "FILE-AG01-001",
                "file_name": "sample-paper.pdf",
                "mime_type": "application/pdf",
                "file_url": "project-file:FILE-AG01-001",
                "source_type": "project_upload",
                "privacy_level": "internal",
                "purpose": "literature_evidence",
                "uploaded_at": None,
                "metadata": {"parse_status": "parsed"},
            }
        ]
        payload["uploaded_file_context"] = [
            {
                "file_id": "FILE-AG01-001",
                "name": "sample-paper.pdf",
                "mime_type": "application/pdf",
                "parse_status": "parsed",
                "parsed": {
                    "kind": "pdf",
                    "page_count": 2,
                    "excerpts": [
                        {
                            "page": 2,
                            "text": "该研究报告了混合编码器在边界建模上的结果，并说明了小样本限制。",
                        }
                    ],
                },
            }
        ]
    return {
        "schema_version": "1.0.0",
        "request_id": "REQ-AG01-V3-TEST",
        "trace_id": "TRC-AG01-V3-TEST",
        "project_id": "PRJ-AG01-V3-TEST",
        "base_project_version": 3,
        "session_id": None,
        "task_type": "research_insight",
        "user_query": payload["user_input"],
        "input_files": input_files,
        "context_snapshot": {
            "scope": "direct_agent_chat",
            "source_title": "仅提供题名的用户线索",
            "source_doi": "10.0000/unverified",
            "source_url": "https://example.invalid/unverified",
        },
        "payload": payload,
        "requested_output": {
            "language": "zh-CN",
            "formats": ["structured_json", "summary_text"],
            "citation_required": True,
        },
        "caller": {"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def _prepared(document: dict, *, with_upload: bool = True) -> dict:
    parse = _main(document, "N02_PARSE_VALIDATE_AND_PREPARE")
    return parse(json.dumps(_request(with_upload=with_upload), ensure_ascii=False))


def test_v3_export_is_compact_and_uses_only_supported_core_nodes() -> None:
    document = _document()
    nodes = document["flowData"]["nodes"]
    assert document["flowMeta"]["name"] == EXPORT_PATH.stem
    assert len(nodes) == 16
    assert len(document["flowData"]["edges"]) == 19
    assert sum(node["type"] == "大模型" for node in nodes) == 1
    assert sum(node["type"] == "知识库" for node in nodes) == 2
    assert not any(node["type"] in {"迭代", "工具"} for node in nodes)
    assert "AG01_ResearchInsight" in EXPORT_PATH.read_text(encoding="utf-8")
    assert "0.3.0-dev" in EXPORT_PATH.read_text(encoding="utf-8")


def test_v3_kb_roles_and_bindings_are_explicit() -> None:
    document = _document()
    kb01 = _node(document, "N04_RETRIEVE_KB01_AUTHORITY")
    kb03 = _node(document, "N05_RETRIEVE_KB03_PAPERS")
    assert [item["name"] for item in kb01["data"]["nodeParam"]["repoList"]] == [
        "KB01_Auth_DEV_v01"
    ]
    assert [item["name"] for item in kb03["data"]["nodeParam"]["repoList"]] == [
        "KB03_Paper_DEV_v01"
    ]
    # 星辰发布回导不保留知识库节点的本地 retryConfig；运行超时由自建
    # SSE 客户端和真实发布验收覆盖。这里仅审计可从发布导出复现的绑定。
    llm = _node(document, "N07_GENERATE_RESEARCH_INSIGHT")
    # 星辰大模型节点只接受固定的 output 运行时端口；业务名由下游输入承担。
    # 回导同样不保留该节点的 retryConfig，真实 SSE 验收覆盖输出协议与超时行为。
    assert [item["name"] for item in llm["data"]["outputs"]] == ["output"]
    gate = _node(document, "N08_GATE_AND_PACKAGE")
    draft_input = next(
        item for item in gate["data"]["inputs"] if item["name"] == "insight_draft_json"
    )
    assert draft_input["schema"]["value"]["content"]["name"] == "output"
    end = _node(document, "结束")
    assert end["data"]["nodeParam"]["outputMode"] == 0
    assert end["data"]["nodeParam"]["template"] == ""


def test_v3_all_edges_references_and_code_signatures_are_valid() -> None:
    document = _document()
    nodes = document["flowData"]["nodes"]
    node_ids = {node["id"] for node in nodes}
    output_ports = {
        (node["id"], output["id"], output["name"])
        for node in nodes
        for output in node.get("data", {}).get("outputs", [])
    }
    for edge in document["flowData"]["edges"]:
        assert edge["source"] in node_ids
        assert edge["target"] in node_ids
    for node in nodes:
        for item in node.get("data", {}).get("inputs", []):
            value = item.get("schema", {}).get("value", {})
            if value.get("type") != "ref":
                continue
            content = value["content"]
            assert (content["nodeId"], content["id"], content["name"]) in output_ports
        if node["type"] != "代码":
            continue
        tree = ast.parse(node["data"]["nodeParam"]["code"])
        main_node = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "main")
        # 平台可能调整画布输入的呈现顺序，但按参数名将变量传入代码节点。
        # 约束名称一一对应，不能把顺序变化误报为工作流合同漂移。
        parameter_names = [arg.arg for arg in main_node.args.args]
        input_names = [item["name"] for item in node["data"]["inputs"]]
        assert len(parameter_names) == len(input_names)
        assert set(parameter_names) == set(input_names)


def test_v3_upload_and_kb_source_path_returns_contract_valid_success() -> None:
    document = _document()
    prepared = _prepared(document)
    assert prepared["route"] == "ready"
    uploaded = json.loads(prepared["uploaded_sources_json"])
    assert uploaded[0]["file_id"] == "FILE-AG01-001"
    assert uploaded[0]["page"] == 2

    build_bundle = _main(document, "N06_BUILD_SOURCE_BUNDLE")
    bundle_result = build_bundle(
        prepared["uploaded_sources_json"],
        [{"title": "科研证据规范", "content": "事实性陈述需要来源定位。", "score": 0.8}],
        [
            {
                "title": "A hybrid model paper",
                "content": "The hybrid model improves boundary modeling under the reported setting.",
                "docId": "DOC-001",
                "chunkId": "CHUNK-001",
                "score": 0.91,
            },
            {"title": "", "content": "metadata incomplete", "docId": "DOC-002", "score": 0.7},
        ],
        prepared["research_context_json"],
    )
    assert bundle_result["evidence_source_count"] == 2
    assert bundle_result["authority_context_count"] == 1
    assert bundle_result["unverified_lead_count"] == 2

    draft = {
        "research_questions": ["混合模型的边界建模优势能否在小样本设置下稳定复现？"],
        "evidence_interpretations": [
            {
                "source_id": "SRC-UPLOAD-01-01",
                "evidence_summary": "上传文献报告了边界建模结果并说明小样本限制。",
                "relation": "partially_supports",
                "claim_ids": ["CLM-AG01-001"],
                "doi": "10.9999/model-invented-doi",
            },
            {
                "source_id": "SRC-FAKE-999",
                "evidence_summary": "不得进入公共证据。",
                "relation": "supports",
                "claim_ids": ["CLM-FAKE-999"],
            },
        ],
        "method_comparison": {
            "comparison_dimensions": ["局部与全局表征"],
            "methods": ["CNN", "CNN-Transformer"],
            "advantages": ["可同时建模局部与全局特征"],
            "limitations": ["小样本泛化仍需验证"],
            "boundary": "只适用于当前来源描述的设置。",
        },
        "research_status": ["已有工作探索混合编码器。"],
        "research_gaps": ["跨数据集稳定性证据不足。"],
        "candidate_innovations": ["设计面向小样本的受控消融与校准策略。"],
        "generation_warnings": [],
    }
    package = _main(document, "N08_GATE_AND_PACKAGE")
    result = package(
        prepared["normalized_request_json"],
        prepared["research_context_json"],
        bundle_result["source_bundle_json"],
        json.dumps(draft, ensure_ascii=False),
        bundle_result["bundle_warnings_json"],
    )
    response = AgentResponse.model_validate_json(result["response_json"])
    assert response.status.value == "success"
    assert len(response.artifacts) == 5
    assert len(response.evidence) == 1
    assert response.evidence[0].source_id == "SRC-UPLOAD-01-01"
    assert response.evidence[0].file_id == "FILE-AG01-001"
    assert response.evidence[0].page == 2
    assert response.evidence[0].doi is None
    assert all(item.source_id != "SRC-FAKE-999" for item in response.evidence)
    assert response.memory_updates
    assert all(item.requires_confirmation for item in response.memory_updates)


def test_v3_no_formal_evidence_returns_artifacts_as_partial_success() -> None:
    document = _document()
    prepared = _prepared(document, with_upload=False)
    build_bundle = _main(document, "N06_BUILD_SOURCE_BUNDLE")
    bundle_result = build_bundle(
        prepared["uploaded_sources_json"],
        [],
        [{"title": "", "content": "unlocated text", "score": 0.9}],
        prepared["research_context_json"],
    )
    package = _main(document, "N08_GATE_AND_PACKAGE")
    result = package(
        prepared["normalized_request_json"],
        prepared["research_context_json"],
        bundle_result["source_bundle_json"],
        json.dumps(
            {
                "research_questions": ["需要补证的问题是什么？"],
                "evidence_interpretations": [],
                "method_comparison": {},
                "research_status": [],
                "research_gaps": ["当前证据不足，无法确认总体研究空白。"],
                "candidate_innovations": ["补充文献后再形成创新假设。"],
                "generation_warnings": ["没有正式证据。"],
            },
            ensure_ascii=False,
        ),
        bundle_result["bundle_warnings_json"],
    )
    response = AgentResponse.model_validate_json(result["response_json"])
    assert response.status.value == "partial_success"
    assert len(response.artifacts) == 5
    assert response.evidence == []
    assert response.quality.citation_check == "insufficient_evidence"
    assert any(item.warning_code == "W_AG01_INSUFFICIENT_EVIDENCE" for item in response.warnings)


def test_v3_manual_debug_and_invalid_contract_routes_are_both_bounded() -> None:
    document = _document()
    parse = _main(document, "N02_PARSE_VALIDATE_AND_PREPARE")
    assert parse("研究医学图像分割模型的泛化问题")["route"] == "ready"

    invalid = parse("{}")
    assert invalid["route"] == "failed"
    package_error = _main(document, "N90_PACKAGE_REQUEST_ERROR")
    result = package_error(
        invalid["route"],
        invalid["errors_json"],
        invalid["questions_json"],
        invalid["request_id"],
        invalid["trace_id"],
        invalid["project_id"],
        invalid["base_project_version"],
    )
    response = AgentResponse.model_validate_json(result["response_json"])
    assert response.status.value == "failed"
    assert response.artifacts == []
    assert response.errors
