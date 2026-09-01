"""Offline regression coverage for AG04's Xingchen outer-response extraction."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "ag04_api_gate.py"
SPEC = importlib.util.spec_from_file_location("ag04_api_gate", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
ag04_api_gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ag04_api_gate)


def _valid_response_json() -> str:
    return json.dumps(
        {
            "schema_version": "1.0.0",
            "response_id": "RSP-MOCK-AG04-001",
            "request_id": "REQ-MOCK-AG04-001",
            "trace_id": "TRC-MOCK-AG04-001",
            "project_id": "PRJ-MOCK-AG04-001",
            "base_project_version": 1,
            "agent_id": "AG04_AcademicOutput",
            "agent_version": "0.1.0-dev",
            "task_type": "academic_output",
            "status": "partial_success",
            "summary_text": "脱敏离线测试摘要。",
            "artifacts": [],
            "evidence": [],
            "memory_updates": [],
            "warnings": [],
            "errors": [],
            "next_actions": [],
            "quality": {
                "schema_valid": True,
                "citation_check": "not_required",
                "evidence_coverage": None,
                "needs_human_review": True,
            },
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
        ensure_ascii=False,
    )


def test_extracts_leading_response_json_before_platform_presentation_lines() -> None:
    expected = _valid_response_json()
    outer_response = {
        "output": expected + "\n脱敏展示摘要\npartial_success",
    }

    extracted = ag04_api_gate._find_agent_response(outer_response)

    assert extracted is not None
    assert json.loads(extracted) == json.loads(expected)


def test_rejects_non_json_output_without_attempting_network() -> None:
    assert ag04_api_gate._find_agent_response({"output": "not json"}) is None
