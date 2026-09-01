# -*- coding: utf-8 -*-

"""Paste-ready code for AG01 N40_BUILD_INSUFFICIENT_EVIDENCE_RESPONSE."""

import json
from datetime import datetime, timezone


AGENT_ID = "AG01_ResearchInsight"
AGENT_VERSION = "0.2.0-dev"
SCHEMA_VERSION = "1.0.0"


def clean_text(value):
    if value is None:
        return ""
    return str(value).strip()


def normalize_base_version(value):
    try:
        version = int(value)
    except Exception:
        return 1
    return version if version >= 1 else 1


def main(
    request_id: str,
    trace_id: str,
    project_id: str,
    base_version: int,
    evidence_quality: str,
    evidence_count: int,
    coverage_complete: bool,
    rejected_json: str,
    insufficient_json: str,
    clean_evid_json: str
):
    """Build a public-contract partial-success response for no-evidence routing."""
    del evidence_quality
    del evidence_count
    del coverage_complete
    del rejected_json
    del insufficient_json
    del clean_evid_json

    summary_text = (
        "已完成来源核验和EvidenceItem构建，但当前没有内容通过"
        "EvidenceItem质量门控。因此现有材料不足以形成可用于后续"
        "Claim、研究现状、研究空白或候选创新分析的可靠证据。"
    )

    response = {
        "schema_version": SCHEMA_VERSION,
        "response_id": "RSP-" + clean_text(request_id) + "-NO-EVIDENCE",
        "request_id": clean_text(request_id),
        "trace_id": clean_text(trace_id),
        "project_id": clean_text(project_id),
        "base_project_version": normalize_base_version(base_version),
        "agent_id": AGENT_ID,
        "agent_version": AGENT_VERSION,
        "task_type": "research_insight",
        "status": "partial_success",
        "summary_text": summary_text,
        "artifacts": [],
        "evidence": [],
        "memory_updates": [],
        "warnings": [],
        "errors": [],
        "next_actions": [
            {
                "action_id": "ACT-AG01-EVIDENCE-ACCESS-001",
                "label": "获取包含可核查摘要或正文的更完整学术来源。",
                "target_task_type": "research_insight",
                "required_object_ids": [],
                "requires_user_confirmation": True
            },
            {
                "action_id": "ACT-AG01-EVIDENCE-QUERY-002",
                "label": "调整检索问题，使来源内容更直接覆盖目标研究问题。",
                "target_task_type": "research_insight",
                "required_object_ids": [],
                "requires_user_confirmation": True
            },
            {
                "action_id": "ACT-AG01-EVIDENCE-DOCUMENT-003",
                "label": "如已有正式论文PDF、全文或其他可核验材料，可继续进行EvidenceItem抽取。",
                "target_task_type": "research_insight",
                "required_object_ids": [],
                "requires_user_confirmation": True
            },
            {
                "action_id": "ACT-AG01-EVIDENCE-BOUNDARY-004",
                "label": "在获得有效EvidenceItem之前，不生成关键Claim、研究空白或创新性结论。",
                "target_task_type": "research_insight",
                "required_object_ids": [],
                "requires_user_confirmation": False
            }
        ],
        "quality": {
            "schema_valid": True,
            "citation_check": "insufficient_evidence",
            "evidence_coverage": 0.0,
            "needs_human_review": True
        },
        "created_at": datetime.now(timezone.utc).isoformat()
    }

    return {
        "response_json": json.dumps(response, ensure_ascii=False),
        "summary_text": summary_text,
        "status": "partial_success"
    }
