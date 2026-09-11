#!/usr/bin/env python3
"""Create a redacted, offline inventory of the exported Xingchen workflows.

The inventory is deliberately derived only from ``docs/Agent``.  It does not
load environment settings, contact Xingchen, or retain platform user/account
identifiers that may be present in an export.  This makes it suitable as the
repeatable evidence source for R5 configuration reviews.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPORTS: dict[str, str] = {
    "AG01": "AG01_ResearchInsight_DEV_v3.0.yml",
    "AG02": "AG02_ExperimentDesign_DEV_v0.2.yml",
    "AG03": "AG03_ResultValidation_DEV_v0.2.yml",
    "AG04": "AG04_AcademicOutput_DEV_v0.2.yml",
}
ROLE_TARGETS = {
    "AG00": "项目阶段判断、前置依赖检查、下一 Agent 建议和统一追问",
    "AG01": "文献/检索来源、证据矩阵、研究问题、缺口和创新候选",
    "AG02": "数据划分、基线、指标、消融、资源和风险方案",
    "AG03": "描述性分析或假设验证、统计结果、效应量、图表引用和结论边界",
    "AG04": "已确认结果/可核验文献约束下的论文材料、引用审计和忠实度报告",
}
WORKFLOW_EXPECTATIONS: dict[str, dict[str, Any]] = {
    "AG01": {
        "workflow_name": "AG01_ResearchInsight_DEV_v3.0",
        "agent_id": "AG01_ResearchInsight",
        "task_type": "research_insight",
        "response_version": "0.3.0-dev",
        "required_kb_prefixes": ["KB01_", "KB03_"],
        "allowed_kb_prefixes": ["KB01_", "KB03_"],
    },
    "AG02": {
        "workflow_name": "AG02_ExperimentDesign_DEV_v0.2",
        "agent_id": "AG02_ExperimentDesign",
        "task_type": "experiment_design",
        "response_version": "0.2.0-dev",
        "required_kb_prefixes": ["KB02_"],
        "allowed_kb_prefixes": ["KB02_"],
    },
    "AG03": {
        "workflow_name": "AG03_ResultValidation_DEV_v0.2",
        "agent_id": "AG03_ResultValidation",
        "task_type": "result_validation",
        "response_version": "0.2.0-dev",
        "required_kb_prefixes": ["KB02_"],
        "allowed_kb_prefixes": ["KB02_", "KB04_"],
    },
    "AG04": {
        "workflow_name": "AG04_AcademicOutput_DEV_v0.2",
        "agent_id": "AG04_AcademicOutput",
        "task_type": "academic_output",
        "response_version": "0.2.0-dev",
        "required_kb_prefixes": ["KB02_"],
        "allowed_kb_prefixes": ["KB02_", "KB04_"],
    },
}


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _iter_dicts(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _iter_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_dicts(child)


def _kb_entries(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract only repository metadata that is useful for reproducibility."""
    param = _as_dict(_as_dict(node.get("data")).get("nodeParam"))
    repo_ids = param.get("repoId")
    if not isinstance(repo_ids, list) or not repo_ids:
        return []
    repo_list = param.get("repoList")
    repositories = []
    if isinstance(repo_list, list):
        repositories.extend(item for item in repo_list if isinstance(item, dict))
    repos = param.get("repos")
    if isinstance(repos, list):
        repositories.extend(item for item in repos if isinstance(item, dict))
    by_id: dict[str, dict[str, Any]] = {}
    for item in repositories:
        repository_id = str(item.get("outerRepoId") or item.get("repoId") or item.get("coreRepoId"))
        if repository_id not in by_id or len(item) > len(by_id[repository_id]):
            by_id[repository_id] = item
    entries = []
    for repo_id in sorted({str(value) for value in repo_ids}):
        metadata = by_id.get(repo_id, {})
        entries.append(
            {
                "name": metadata.get("name"),
                "file_count": metadata.get("fileCount"),
                "char_count": metadata.get("charCount"),
                "updated_at": metadata.get("updateTime"),
                "retrieval": {
                    "mode": param.get("search_mode"),
                    "top_n": param.get("topN"),
                    "score_threshold": param.get("score"),
                    "rag_type": param.get("ragType"),
                },
            }
        )
    return entries


def _model_configs(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    models: dict[tuple[str, str], set[str]] = {}
    for node in nodes:
        parameter = _as_dict(_as_dict(node.get("data")).get("nodeParam"))
        model = parameter.get("model")
        domain = parameter.get("domain")
        if isinstance(model, str) and isinstance(domain, str):
            models.setdefault((model, domain), set()).add(str(parameter.get("modelName") or ""))
    return [
        {
            "provider": provider,
            "domain": domain,
            "display_names": sorted(name for name in display_names if name) or None,
        }
        for (provider, domain), display_names in sorted(models.items())
    ]


def _reference_integrity(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify that input references still point to existing exported output ports.

    Xingchen can regenerate a knowledge-base output port ID when a repository is
    rebound. It does not always rewrite a downstream code-node reference in the
    same export, so binding names alone are insufficient evidence that RAG data
    reaches the source gate.
    """
    ports = {
        (node.get("id"), output.get("id"), output.get("name"))
        for node in nodes
        for output in _as_dict(node.get("data")).get("outputs", [])
        if isinstance(output, dict)
    }
    mismatches = []
    for node in nodes:
        data = _as_dict(node.get("data"))
        for item in data.get("inputs", []):
            if not isinstance(item, dict):
                continue
            value = _as_dict(_as_dict(item.get("schema")).get("value"))
            if value.get("type") != "ref":
                continue
            source = _as_dict(value.get("content"))
            ref = (source.get("nodeId"), source.get("id"), source.get("name"))
            if ref not in ports:
                mismatches.append({
                    "target_node": data.get("label"),
                    "target_input": item.get("name"),
                    "source_node_id": source.get("nodeId"),
                    "source_output_name": source.get("name"),
                })
    return {"passed": not mismatches, "mismatches": mismatches}


def _workflow_inventory(
    agent: str,
    path: Path,
    expectations: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    raw = path.read_bytes()
    document = _as_dict(yaml.safe_load(raw.decode("utf-8")))
    flow_meta = _as_dict(document.get("flowMeta"))
    nodes = [item for item in _as_dict(document.get("flowData")).get("nodes", []) if isinstance(item, dict)]
    reference_integrity = _reference_integrity(nodes)
    bindings = [entry for node in nodes for entry in _kb_entries(node)]
    expectation = expectations[agent]
    binding_names = sorted({str(item["name"]) for item in bindings if item.get("name")})
    required_prefixes = expectation["required_kb_prefixes"]
    allowed_prefixes = expectation["allowed_kb_prefixes"]
    knowledge_base_check = {
        "required_prefixes": required_prefixes,
        "allowed_prefixes": allowed_prefixes,
        "missing_required_prefixes": [
            prefix for prefix in required_prefixes if not any(name.startswith(prefix) for name in binding_names)
        ],
        "unexpected_bindings": [
            name for name in binding_names if not any(name.startswith(prefix) for prefix in allowed_prefixes)
        ],
    }
    identity_checks = {
        "filename_matches_workflow_name": path.stem == flow_meta.get("name"),
        "workflow_name_matches_expected": flow_meta.get("name") == expectation["workflow_name"],
        "expected_agent_id_present": raw.count(expectation["agent_id"].encode("utf-8")) > 0,
        "expected_task_type_present": raw.count(expectation["task_type"].encode("utf-8")) > 0,
        "expected_response_version_present": raw.count(expectation["response_version"].encode("utf-8")) > 0,
        "legacy_response_version_absent": raw.count(b"0.1.0-dev") == 0,
    }
    knowledge_base_check["passed"] = not (
        knowledge_base_check["missing_required_prefixes"]
        or knowledge_base_check["unexpected_bindings"]
    )
    identity_checks["passed"] = all(identity_checks.values())
    observations = _observations(agent, path.name, flow_meta.get("name"), bindings)
    if not reference_integrity["passed"]:
        observations.append(
            "存在下游输入引用已失效；知识库重新绑定后需重新选择对应输出变量。"
        )
    return {
        "agent": agent,
        "export_file": path.name,
        "export_sha256": hashlib.sha256(raw).hexdigest(),
        "export_last_modified_local": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
        "workflow_name": flow_meta.get("name"),
        "node_count": len(nodes),
        "models": _model_configs(nodes),
        "knowledge_base_bindings": bindings,
        "knowledge_base_check": knowledge_base_check,
        "identity_checks": identity_checks,
        "reference_integrity": reference_integrity,
        "audit_passed": bool(
            identity_checks["passed"]
            and knowledge_base_check["passed"]
            and reference_integrity["passed"]
        ),
        "role_target": ROLE_TARGETS[agent],
        "observations": observations,
    }


def _observations(agent: str, filename: str, workflow_name: Any, bindings: list[dict[str, Any]]) -> list[str]:
    observations: list[str] = []
    if not bindings:
        observations.append("导出配置未发现知识库节点绑定；不能据此证明检索增强已启用。")
    else:
        names = sorted({str(item.get("name")) for item in bindings if item.get("name")})
        observations.append(f"导出配置绑定知识库：{', '.join(names) or '名称缺失'}。")
    if Path(filename).stem != workflow_name:
        observations.append("导出文件名与 flowMeta.name 不一致。")
    if agent == "AG01" and not any(str(item.get("name", "")).startswith("KB03_") for item in bindings):
        observations.append("AG01 尚未导出独立 KB03 论文语料绑定；R5.2 保持部分完成。")
    return observations


def build_inventory(
    agent_directory: Path | None = None,
    *,
    ag01_export_version: str = "v3.0",
) -> dict[str, Any]:
    """Return the complete inventory without writing a file or making network calls."""
    if ag01_export_version not in {"v2.0", "v2.1", "v3.0"}:
        raise ValueError("ag01_export_version must be v2.0, v2.1, or v3.0")
    directory = agent_directory or PROJECT_ROOT / "docs" / "Agent"
    exports = dict(EXPORTS)
    expectations = {
        agent: dict(expectation)
        for agent, expectation in WORKFLOW_EXPECTATIONS.items()
    }
    exports["AG01"] = f"AG01_ResearchInsight_DEV_{ag01_export_version}.yml"
    expectations["AG01"]["workflow_name"] = (
        f"AG01_ResearchInsight_DEV_{ag01_export_version}"
    )
    expectations["AG01"]["response_version"] = (
        "0.3.0-dev" if ag01_export_version == "v3.0" else "0.2.0-dev"
    )
    workflows = []
    missing_exports = []
    for agent, filename in exports.items():
        path = directory / filename
        if path.is_file():
            workflows.append(_workflow_inventory(agent, path, expectations))
        else:
            missing_exports.append({"agent": agent, "expected_export_file": filename})
    audit_ready = not missing_exports and all(workflow["audit_passed"] for workflow in workflows)
    return {
        "inventory_schema_version": "1.0.0",
        "scope": "R5 Xingchen workflow exports and knowledge-base bindings; offline only",
        "ag01_export_version": ag01_export_version,
        "platform_agent_ag00": {
            "agent": "AG00",
            "role_target": ROLE_TARGETS["AG00"],
            "export_status": "not_available",
            "observation": "docs/Agent 中没有 AG00 星辰工作流导出；当前只能审计自建编排实现。",
        },
        "workflows": workflows,
        "missing_expected_exports": missing_exports,
        "audit_status": "ready" if audit_ready else "not_ready",
        "failed_agents": [workflow["agent"] for workflow in workflows if not workflow["audit_passed"]],
        "knowledge_base_acceptance": {
            "required_inventory": ["KB01", "KB02", "KB03", "KB04"],
            "confirmed_from_exports": sorted(
                {
                    binding["name"]
                    for workflow in workflows
                    for binding in workflow["knowledge_base_bindings"]
                    if binding.get("name")
                }
            ),
            "status": (
                "bindings_ready_retrieval_deferred"
                if audit_ready
                else "not_ready"
            ),
            "reason": (
                "导出绑定符合当前 Agent 边界；R5.1 检索质量仍按实施决策暂缓。"
                if audit_ready
                else "至少一份导出存在必需库缺失、错库绑定或身份/版本漂移。"
            ),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit exported Xingchen workflows without network access.")
    parser.add_argument("--agent-directory", type=Path, default=PROJECT_ROOT / "docs" / "Agent")
    parser.add_argument(
        "--ag01-export-version",
        choices=("v2.0", "v2.1", "v3.0"),
        default="v3.0",
        help="Select an AG01 export revision; this remains an offline audit.",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    serialized = json.dumps(
        build_inventory(
            args.agent_directory,
            ag01_export_version=args.ag01_export_version,
        ),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    if args.output is None:
        print(serialized)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
