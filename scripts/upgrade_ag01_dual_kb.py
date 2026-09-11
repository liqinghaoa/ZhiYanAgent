#!/usr/bin/env python3
"""Prepare the AG01 v2.0 dual-KB export without inventing a KB03 repository ID."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]
AGENT_DIRECTORY = PROJECT_ROOT / "docs" / "Agent"
SOURCE_PATH = AGENT_DIRECTORY / "AG01_ResearchInsight_DEV_2.0.yml"
TARGET_PATH = AGENT_DIRECTORY / "AG01_ResearchInsight_DEV_v2.0.yml"

KB01_QUERY_LABEL = "N41A_BUILD_KB01_QUERY"
KB01_RETRIEVE_LABEL = "N41B_RETRIEVE_KB01_LITERATURE"
KB03_QUERY_LABEL = "N41C_BUILD_KB03_QUERY"
KB03_RETRIEVE_LABEL = "N41D_RETRIEVE_KB03_PAPERS"
N42_LABEL = "N42_BUILD_CLAIMS_AND_METHOD_COMPARISON"
DOWNSTREAM_LABELS = (
    N42_LABEL,
    "N43_BUILD_RESEARCH_STATUS_AND_LIMITATIONS",
    "N44_BUILD_RESEARCH_GAP_CANDIDATES",
)

KB03_QUERY_NODE_ID = "ifly-code::7be215eb-48de-4a02-a424-48bc5d83973a"
KB03_QUERY_OUTPUT_ID = "558ab620-f240-4f95-a4e3-b7c903b91cb6"
KB03_RETRIEVE_NODE_ID = "knowledge-base::ec94bff5-af0a-44ea-94f6-3888e0d9db9a"
KB03_RESULTS_OUTPUT_ID = "7b693568-b27e-45a7-a83b-a1023175f57a"

KB03_QUERY_CODE = r'''# -*- coding: utf-8 -*-
import json
import re


def _text(value):
    return "" if value is None else str(value).strip()


def _load_object(value):
    if isinstance(value, dict):
        return value
    text = _text(value)
    if not text:
        return {}
    try:
        loaded = json.loads(text)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def _collect_text(value, collected):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"question", "query", "title", "focus", "research_object"}:
                text = _text(item)
                if text:
                    collected.append(text)
            elif isinstance(item, (dict, list)):
                _collect_text(item, collected)
    elif isinstance(value, list):
        for item in value:
            _collect_text(item, collected)


def main(research_topic, question_plan_json, request_json):
    topic = re.sub(r"\s+", " ", _text(research_topic))
    question_texts = []
    _collect_text(_load_object(question_plan_json), question_texts)

    request = _load_object(request_json)
    payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
    scope_values = payload.get("knowledge_base_scope") or []
    constraints = payload.get("research_constraints") or []

    unique_questions = []
    for item in question_texts:
        normalized = re.sub(r"\s+", " ", item).strip()
        if normalized and normalized not in unique_questions:
            unique_questions.append(normalized)

    query_parts = []
    if topic:
        query_parts.append("研究主题：" + topic)
    if unique_questions:
        query_parts.append("研究问题：" + "；".join(unique_questions[:4]))
    if isinstance(constraints, list) and constraints:
        query_parts.append("研究约束：" + "；".join(_text(item) for item in constraints[:4] if _text(item)))
    if isinstance(scope_values, list) and scope_values:
        query_parts.append("检索范围：" + "；".join(_text(item) for item in scope_values[:4] if _text(item)))
    if not query_parts:
        query_parts.append("检索与当前研究问题直接相关的论文证据、方法比较、局限与研究空白。")

    return {"kb03_query": "\n".join(query_parts)[:1200]}
'''

KB03_BOUNDARY = """

【KB03 论文语料线索】
{{kb03_results}}

【KB03 使用边界】
kb03_results 仅作为论文检索线索，必须与 KB01 权威上下文分开处理。
不得把 KB03 片段自动升级为 EvidenceItem、已验证来源或用户确认事实。
缺少题名以及 DOI、URL、页码、章节或片段标识时，不得生成正式证据 ID。
KB03 空命中时必须保留证据不足边界，不得补写论文题名、作者、DOI、数值或结论。
研究空白和创新点只能保持 candidate / pending_user / not_verified 状态。
"""


def _node_by_label(nodes: list[dict[str, Any]], label: str) -> dict[str, Any]:
    return next(node for node in nodes if node.get("data", {}).get("label") == label)


def _new_edge(source: str, target: str) -> dict[str, Any]:
    return {
        "source": source,
        "target": target,
        "type": "customEdge",
        "id": f"reactflow__edge-{source}-{target}",
        "markerEnd": {"color": "#6356EA", "type": "arrow"},
        "data": {"edgeType": "curve"},
    }


def _replace_legacy_versions(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("0.1.0-dev", "0.2.0-dev")
    if isinstance(value, list):
        return [_replace_legacy_versions(item) for item in value]
    if isinstance(value, dict):
        return {key: _replace_legacy_versions(item) for key, item in value.items()}
    return value


def _build_query_node(kb01_query: dict[str, Any]) -> dict[str, Any]:
    node = copy.deepcopy(kb01_query)
    node["id"] = KB03_QUERY_NODE_ID
    node["position"] = {"x": 9010.0, "y": 4170.0}
    node["positionAbsolute"] = dict(node["position"])
    data = node["data"]
    data["label"] = KB03_QUERY_LABEL
    data["description"] = "构造独立 KB03 论文语料检索 query。"
    data["nodeParam"]["code"] = KB03_QUERY_CODE
    for index, item in enumerate(data["inputs"], start=1):
        item["id"] = f"1b836bc1-8900-45ce-b6ad-63ee20bb6b{index:02d}"
    data["inputs"].append(
        {
            "id": "1b836bc1-8900-45ce-b6ad-63ee20bb6b03",
            "name": "request_json",
            "nameErrMsg": "",
            "schema": {
                "type": "string",
                "value": {
                    "type": "ref",
                    "content": {
                        "name": "request_json",
                        "id": "1d59ecdf-11b2-48d3-907d-aa0112441149",
                        "nodeId": "node-start::d61b0f71-87ee-475e-93ba-f1607f0ce783",
                    },
                    "contentErrMsg": "",
                },
            },
            "fileType": "",
        }
    )
    data["outputs"] = [
        {
            "id": KB03_QUERY_OUTPUT_ID,
            "name": "kb03_query",
            "nameErrMsg": "",
            "schema": {"type": "string", "default": ""},
        }
    ]
    return node


def _build_retrieve_node(kb01_retrieve: dict[str, Any]) -> dict[str, Any]:
    node = copy.deepcopy(kb01_retrieve)
    node["id"] = KB03_RETRIEVE_NODE_ID
    node["position"] = {"x": 9025.0, "y": 4380.0}
    node["positionAbsolute"] = dict(node["position"])
    data = node["data"]
    data["label"] = KB03_RETRIEVE_LABEL
    data["description"] = "KB03 论文语料检索；导入后必须在星辰平台手动绑定 KB03。"
    input_item = data["inputs"][0]
    input_item["id"] = "9ef3e19f-4b55-44e5-a018-287c2996d34d"
    input_item["schema"]["value"]["content"] = {
        "name": "kb03_query",
        "id": KB03_QUERY_OUTPUT_ID,
        "nodeId": KB03_QUERY_NODE_ID,
    }
    output_item = data["outputs"][0]
    output_item["id"] = KB03_RESULTS_OUTPUT_ID
    for index, prop in enumerate(output_item["schema"].get("properties", []), start=1):
        prop["id"] = f"5e7cc54f-afec-4544-b824-6062ea738{index:03d}"
    parameter = data["nodeParam"]
    parameter["repoId"] = []
    parameter["repoList"] = []
    parameter["repoIdErrMsg"] = "导入后请手动绑定 KB03 论文语料库"
    return node


def _add_downstream_input(node: dict[str, Any], index: int) -> None:
    inputs = node["data"].setdefault("inputs", [])
    if not any(item.get("name") == "kb03_results" for item in inputs):
        inputs.append(
            {
                "id": f"2501d3de-dabe-407f-825f-e06df2939{index:03d}",
                "name": "kb03_results",
                "nameErrMsg": "",
                "schema": {
                    "type": "array-object",
                    "value": {
                        "type": "ref",
                        "content": {
                            "name": "results",
                            "id": KB03_RESULTS_OUTPUT_ID,
                            "nodeId": KB03_RETRIEVE_NODE_ID,
                        },
                        "contentErrMsg": "",
                    },
                },
                "fileType": "",
            }
        )
    parameter = node["data"]["nodeParam"]
    for key in ("template", "systemTemplate"):
        if isinstance(parameter.get(key), str) and "{{kb03_results}}" not in parameter[key]:
            parameter[key] += KB03_BOUNDARY


def upgrade(document: dict[str, Any]) -> dict[str, Any]:
    document = _replace_legacy_versions(document)
    nodes = document["flowData"]["nodes"]
    edges = document["flowData"]["edges"]
    labels = {node.get("data", {}).get("label") for node in nodes}
    if KB03_QUERY_LABEL in labels or KB03_RETRIEVE_LABEL in labels:
        raise ValueError("AG01 export already contains the R5.2 KB03 nodes")

    kb01_query = _node_by_label(nodes, KB01_QUERY_LABEL)
    kb01_retrieve = _node_by_label(nodes, KB01_RETRIEVE_LABEL)
    n42 = _node_by_label(nodes, N42_LABEL)
    query_node = _build_query_node(kb01_query)
    retrieve_node = _build_retrieve_node(kb01_retrieve)
    nodes.extend([query_node, retrieve_node])

    old_source = kb01_retrieve["id"]
    old_target = n42["id"]
    edges[:] = [
        edge
        for edge in edges
        if not (edge.get("source") == old_source and edge.get("target") == old_target)
    ]
    edges.extend(
        [
            _new_edge(old_source, KB03_QUERY_NODE_ID),
            _new_edge(KB03_QUERY_NODE_ID, KB03_RETRIEVE_NODE_ID),
            _new_edge(KB03_RETRIEVE_NODE_ID, old_target),
        ]
    )

    for index, label in enumerate(DOWNSTREAM_LABELS, start=1):
        _add_downstream_input(_node_by_label(nodes, label), index)
    return document


def main() -> int:
    source = SOURCE_PATH if SOURCE_PATH.is_file() else TARGET_PATH
    if not source.is_file():
        raise FileNotFoundError("AG01 v2.0 source export is missing")
    if source.parent.resolve() != AGENT_DIRECTORY.resolve():
        raise RuntimeError("AG01 source path escaped docs/Agent")
    document = yaml.safe_load(source.read_text(encoding="utf-8"))
    upgraded = upgrade(document)
    serialized = yaml.safe_dump(
        upgraded,
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )
    TARGET_PATH.write_text(serialized, encoding="utf-8", newline="\n")
    if source.resolve() != TARGET_PATH.resolve():
        source.unlink()
    print(TARGET_PATH.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
