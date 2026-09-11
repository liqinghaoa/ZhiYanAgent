"""Build a same-contract AG01 baseline with KB03 disabled.

The generated file keeps the published AG01 v3.0 input, model, gate, and output
contract unchanged.  It removes the KB03 retrieval node and feeds N06 an empty
paper-results array, so the file can be imported as the no-KB03 RAG baseline.
"""

from __future__ import annotations

import copy
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "Agent" / "AG01_ResearchInsight_DEV_v3.0.yml"
TARGET = ROOT / "docs" / "Agent" / "AG01_ResearchInsight_DEV_v3.0_NO_KB03_BASELINE.yml"


def _node(document: dict, label: str) -> dict:
    return next(
        node for node in document["flowData"]["nodes"]
        if node.get("data", {}).get("label") == label
    )


def build() -> dict:
    document = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))
    document = copy.deepcopy(document)
    nodes = document["flowData"]["nodes"]
    kb03 = _node(document, "N05_RETRIEVE_KB03_PAPERS")
    kb03_id = kb03["id"]
    document["flowData"]["nodes"] = [node for node in nodes if node["id"] != kb03_id]

    n04 = _node(document, "N04_RETRIEVE_KB01_AUTHORITY")
    n06 = _node(document, "N06_BUILD_SOURCE_BUNDLE")
    n04_id = n04["id"]
    n06_id = n06["id"]
    for item in n06["data"]["inputs"]:
        if item.get("name") != "kb03_results":
            continue
        item["schema"]["value"] = {
            "type": "literal",
            "content": "[]",
            "contentErrMsg": "",
        }
        item["fileType"] = ""

    edges = [
        edge for edge in document["flowData"]["edges"]
        if edge.get("source") != kb03_id and edge.get("target") != kb03_id
    ]
    if not any(edge.get("source") == n04_id and edge.get("target") == n06_id for edge in edges):
        edges.append({"source": n04_id, "target": n06_id})
    document["flowData"]["edges"] = edges
    document["flowMeta"]["name"] = "AG01_ResearchInsight_DEV_v3.0_NO_KB03_BASELINE"
    document["flowMeta"]["description"] = (
        "AG01 v3.0 同合同 RAG 基线；禁用 KB03，仅保留 KB01 权威上下文。"
    )
    return document


def main() -> None:
    document = build()
    TARGET.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    print(TARGET)
    print(f"nodes={len(document['flowData']['nodes'])} edges={len(document['flowData']['edges'])}")


if __name__ == "__main__":
    main()
