#!/usr/bin/env python3
"""Run a real, redacted API gate for the published AG01 Xingchen workflow.

This program intentionally follows ``workflow_openapi_demo_python.py`` for the
transport contract.  It does not implement AG00 routing or call AG02--AG04.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import ssl
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import Settings, get_settings


EXPECTED_AGENT_ID = "AG01_ResearchInsight"
EXPECTED_TASK_TYPE = "research_insight"
EXPECTED_SCHEMA_VERSION = "1.0.0"
EXPECTED_REQUEST_ID = "REQ-P0-AG01-001"
EXPECTED_TRACE_ID = "TRC-P0-AG01-001"
EXPECTED_PROJECT_ID = "PRJ-DEMO-001"
EXPECTED_PROJECT_VERSION = 1
NEGATIVE_FLOW_ID = "INVALID-AG01-FLOW-ID-P0-2"
VALID_STATUSES = {"success", "partial_success", "need_user_input", "failed", "blocked"}
VALID_UPDATE_OPERATIONS = {"append", "update", "change_status", "supersede", "archive", "link"}
VALID_CONFIRMATION_STATUSES = {
    "not_required",
    "pending_user",
    "user_confirmed",
    "pending_expert",
    "expert_confirmed",
    "rejected",
}
VALID_OBJECT_STATUSES = {
    "draft",
    "proposed",
    "user_confirmed",
    "expert_confirmed",
    "validated",
    "partially_supported",
    "unsupported",
    "rejected",
    "superseded",
    "archived",
}
VALID_ARTIFACT_TYPES = {
    "literature_evidence_table", "method_comparison", "research_status_summary",
    "research_question_set", "candidate_innovation_set", "evidence_chain",
    "research_hypothesis_set", "experiment_matrix", "statistical_analysis_plan",
    "implementation_checklist", "risk_register", "result_summary_table",
    "statistical_test_report", "figure", "conclusion_validation_report",
    "supplementary_experiment_plan", "paper_outline", "section_draft",
    "figure_caption", "table_caption", "citation_audit", "terminology_audit",
    "project_archive",
}
AG01_REQUIRED_VARIABLE_NAMES = (
    "XINGCHEN_WORKFLOW_API_BASE",
    "XINGCHEN_API_KEY",
    "XINGCHEN_API_SECRET",
    "AG01_FLOW_ID",
)


@dataclass(frozen=True, repr=False)
class Ag01GateRuntimeConfig:
    """Internal adapter from shared Settings to the official workflow call."""

    api_base: str | None
    api_key: str | None
    api_secret: str | None
    flow_id: str | None
    connect_timeout_seconds: int
    read_timeout_seconds: int

    def missing_variable_names(self) -> tuple[str, ...]:
        values = (self.api_base, self.api_key, self.api_secret, self.flow_id)
        return tuple(
            name for name, value in zip(AG01_REQUIRED_VARIABLE_NAMES, values, strict=True) if not value
        )


def ag01_gate_runtime_config(settings: Settings) -> Ag01GateRuntimeConfig:
    """Map only the established AG01 environment variable names into the Gate."""
    return Ag01GateRuntimeConfig(
        api_base=settings.xingchen_workflow_api_base,
        api_key=settings.xingchen_api_key,
        api_secret=settings.xingchen_api_secret,
        flow_id=settings.ag01_flow_id,
        connect_timeout_seconds=settings.xingchen_connect_timeout_seconds,
        read_timeout_seconds=settings.xingchen_read_timeout_seconds,
    )


def parse_workflow_endpoint(endpoint: str):
    """Preserve the official Demo's host/path split without changing the configured URL."""
    return urlsplit(endpoint)


def build_agent_request() -> dict[str, Any]:
    """Build the frozen public-contract request using the P0-2 test semantics."""
    created_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    user_input = "请围绕腹部MRI L3层多区域骨骼肌分割，识别可验证的研究问题与候选创新方向。"
    return {
        "schema_version": EXPECTED_SCHEMA_VERSION,
        "request_id": EXPECTED_REQUEST_ID,
        "trace_id": EXPECTED_TRACE_ID,
        "project_id": EXPECTED_PROJECT_ID,
        "base_project_version": EXPECTED_PROJECT_VERSION,
        "session_id": "p0-ag01-api-gate",
        "task_type": EXPECTED_TASK_TYPE,
        "user_query": user_input,
        "input_files": [],
        "context_snapshot": {
            "schema_version": EXPECTED_SCHEMA_VERSION,
            "project_id": EXPECTED_PROJECT_ID,
            "project_version": EXPECTED_PROJECT_VERSION,
            "project_stage": "research_positioning",
            "research_topic": "腹部MRI L3层多区域骨骼肌分割",
        },
        "payload": {"user_input": user_input},
        "requested_output": {
            "language": "zh-CN",
            "formats": ["structured_json", "summary_text"],
            "citation_required": True,
        },
        "caller": {"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.1.0-dev"},
        "created_at": created_at,
    }


def scalar_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def add_type_check(results: list[tuple[str, bool]], response: dict[str, Any], name: str, expected: type) -> None:
    results.append((f"{name} is {expected.__name__}", isinstance(response.get(name), expected)))


def validate_artifacts(items: list[Any]) -> bool:
    for item in items:
        if not isinstance(item, dict):
            return False
        required = {
            "artifact_id": str, "artifact_type": str, "title": str, "content_type": str,
            "summary": str, "structured_data": dict, "source_agent": str,
            "source_agent_version": str, "object_status": str,
            "confirmation_status": str, "evidence_ids": list, "created_at": str, "version": int,
        }
        if any(not isinstance(item.get(key), value_type) for key, value_type in required.items()):
            return False
        if item["artifact_type"] not in VALID_ARTIFACT_TYPES:
            return False
        if item["object_status"] not in VALID_OBJECT_STATUSES:
            return False
        if item["confirmation_status"] not in VALID_CONFIRMATION_STATUSES:
            return False
    return True


def validate_memory_updates(items: list[Any]) -> bool:
    for item in items:
        if not isinstance(item, dict):
            return False
        required = {
            "update_id": str, "operation": str, "target_collection": str,
            "target_object_id": str, "base_project_version": int, "reason": str,
            "source_agent": str, "requires_confirmation": bool,
            "confirmation_status": str, "created_at": str,
        }
        if any(not isinstance(item.get(key), value_type) for key, value_type in required.items()):
            return False
        if item["operation"] not in VALID_UPDATE_OPERATIONS:
            return False
        if item["confirmation_status"] not in VALID_CONFIRMATION_STATUSES:
            return False
        if "new_value" not in item:
            return False
    return True


def validate_warnings(items: list[Any]) -> bool:
    return all(
        isinstance(item, dict)
        and scalar_string(item.get("warning_code"))
        and scalar_string(item.get("message"))
        and isinstance(item.get("affected_object_ids"), list)
        and scalar_string(item.get("suggested_action"))
        for item in items
    )


def validate_errors(items: list[Any]) -> bool:
    return all(
        isinstance(item, dict)
        and scalar_string(item.get("error_code"))
        and scalar_string(item.get("message"))
        and isinstance(item.get("recoverable"), bool)
        and (item.get("field") is None or isinstance(item.get("field"), str))
        and (item.get("suggested_action") is None or isinstance(item.get("suggested_action"), str))
        for item in items
    )


def validate_agent_response(response: Any) -> list[tuple[str, bool]]:
    if not isinstance(response, dict):
        return [("AgentResponse is a JSON object", False)]
    checks: list[tuple[str, bool]] = [
        ("schema_version == 1.0.0", response.get("schema_version") == EXPECTED_SCHEMA_VERSION),
        ("response_id has RSP- prefix", scalar_string(response.get("response_id")) and response["response_id"].startswith("RSP-")),
        ("request_id == sent request_id", response.get("request_id") == EXPECTED_REQUEST_ID),
        ("trace_id == sent trace_id", response.get("trace_id") == EXPECTED_TRACE_ID),
        ("project_id == sent project_id", response.get("project_id") == EXPECTED_PROJECT_ID),
        ("base_project_version == 1", response.get("base_project_version") == EXPECTED_PROJECT_VERSION),
        ("agent_id == AG01_ResearchInsight", response.get("agent_id") == EXPECTED_AGENT_ID),
        ("task_type == research_insight", response.get("task_type") == EXPECTED_TASK_TYPE),
        ("status is a public response_status", response.get("status") in VALID_STATUSES),
    ]
    for field in ("agent_version", "summary_text", "created_at"):
        checks.append((f"{field} is a non-empty string", scalar_string(response.get(field))))
    for field in ("artifacts", "evidence", "memory_updates", "warnings", "errors", "next_actions"):
        add_type_check(checks, response, field, list)
    add_type_check(checks, response, "quality", dict)
    if isinstance(response.get("artifacts"), list):
        checks.append(("artifacts follow Artifact types/enums", validate_artifacts(response["artifacts"])))
    if isinstance(response.get("memory_updates"), list):
        checks.append(("memory_updates follow MemoryUpdate types/enums", validate_memory_updates(response["memory_updates"])))
    if isinstance(response.get("warnings"), list):
        checks.append(("warnings follow Warning object types", validate_warnings(response["warnings"])))
    if isinstance(response.get("errors"), list):
        checks.append(("errors follow Error object types", validate_errors(response["errors"])))
    return checks


def find_agent_response(value: Any, depth: int = 0) -> dict[str, Any] | None:
    """Locate a public AgentResponse in a common workflow envelope without logging it."""
    if depth > 8:
        return None
    if isinstance(value, dict):
        if {"response_id", "request_id", "agent_id", "status"}.issubset(value):
            return value
        for child in value.values():
            found = find_agent_response(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_agent_response(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("```"):
            stripped = re.sub(r"^```(?:json)?\s*|\s*```$", "", stripped, flags=re.IGNORECASE).strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                return find_agent_response(json.loads(stripped), depth + 1)
            except json.JSONDecodeError:
                return None
    return None


def response_structure(value: Any, path: str = "$", depth: int = 0) -> list[dict[str, Any]]:
    """Describe an outer response without emitting any workflow text or values."""
    if depth > 4:
        return [{"path": path, "kind": "depth_limit"}]
    if isinstance(value, dict):
        entries = [{"path": path, "kind": "object", "keys": sorted(map(str, value.keys()))}]
        for key, child in value.items():
            entries.extend(response_structure(child, f"{path}.{key}", depth + 1))
        return entries
    if isinstance(value, list):
        entries = [{"path": path, "kind": "array", "length": len(value)}]
        for index, child in enumerate(value[:3]):
            entries.extend(response_structure(child, f"{path}[{index}]", depth + 1))
        return entries
    if isinstance(value, str):
        stripped = value.strip()
        return [{
            "path": path,
            "kind": "string",
            "length": len(value),
            "looks_like_json": stripped.startswith("{") or stripped.startswith("["),
            "looks_like_code_fence": stripped.startswith("```"),
        }]
    return [{"path": path, "kind": type(value).__name__}]


def outer_business_diagnostic(value: Any) -> dict[str, Any]:
    """Classify a Xingchen outer result while never emitting its text values."""
    if not isinstance(value, dict):
        return {"workflow_failure_category": "unknown_outer_response"}
    choice = value.get("choices", [{}])
    first_choice = choice[0] if isinstance(choice, list) and choice and isinstance(choice[0], dict) else {}
    delta = first_choice.get("delta", {}) if isinstance(first_choice.get("delta"), dict) else {}
    content = delta.get("content", "") if isinstance(delta.get("content"), str) else ""
    node = value.get("workflow_step", {}).get("node", {}) if isinstance(value.get("workflow_step"), dict) else {}
    error_outputs = node.get("error_outputs", {}) if isinstance(node, dict) else {}
    code = value.get("code")
    lower_content = content.lower()
    flow_rejection_terms = ("flow_id", "flow id", "workflow")
    rejection_terms = ("invalid", "not found", "not exist", "不存在", "无效", "错误")
    if any(term in lower_content for term in flow_rejection_terms) and any(term in lower_content for term in rejection_terms):
        category = "invalid_flow_id_rejected"
    elif isinstance(code, int) and code != 0:
        category = "workflow_business_error"
    elif isinstance(error_outputs, dict) and error_outputs:
        category = "workflow_node_error"
    else:
        category = "agent_response_not_found"
    return {
        "workflow_business_code": code if isinstance(code, int) else None,
        "workflow_message_preview": redact_text(str(value.get("message", "")), 300),
        "workflow_output_path": "choices[0].delta.content" if isinstance(delta.get("content"), str) else None,
        "workflow_output_length": len(content),
        "workflow_failure_category": category,
    }


def redact_text(value: str, limit: int) -> str:
    """Return a short human-readable diagnostic without credentials or URLs."""
    redacted = re.sub(r"(?i)(bearer\s+)[^\s]+", r"\1[REDACTED]", value)
    redacted = re.sub(r"(?i)((?:api[_ -]?(?:key|secret)|token)\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", redacted)
    redacted = re.sub(r"https?://[^\s]+", "[URL_REDACTED]", redacted)
    return redacted[:limit]


def result_summary(response: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": response.get("status"),
        "response_id": response.get("response_id"),
        "request_id": response.get("request_id"),
        "trace_id": response.get("trace_id"),
        "project_id": response.get("project_id"),
        "summary_text_preview": str(response.get("summary_text", ""))[:300],
        "memory_updates_count": len(response.get("memory_updates", [])),
        "warnings_count": len(response.get("warnings", [])),
        "errors_count": len(response.get("errors", [])),
        "artifacts_count": len(response.get("artifacts", [])),
    }


def emit(event: str, **details: Any) -> None:
    """Emit only an allow-listed, redacted JSON diagnostic."""
    print(json.dumps({"event": event, **details}, ensure_ascii=False, sort_keys=True))


def run_gate(negative: bool) -> int:
    runtime = ag01_gate_runtime_config(get_settings())
    endpoint = runtime.api_base or ""
    api_key = runtime.api_key or ""
    api_secret = runtime.api_secret or ""
    flow_id = NEGATIVE_FLOW_ID if negative else (runtime.flow_id or "")
    missing = list(runtime.missing_variable_names())
    if negative:
        missing = [name for name in missing if name != "AG01_FLOW_ID"]
    mode = "negative" if negative else "real"
    if missing:
        emit("api_gate", mode=mode, call_state="not_called", response_parseable=False,
             contract_valid=False, failure_category="missing_configuration", missing=missing)
        return 2
    parsed = parse_workflow_endpoint(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or not parsed.path:
        emit("api_gate", mode=mode, call_state="not_called", response_parseable=False,
             contract_valid=False, failure_category="invalid_endpoint_configuration")
        return 2
    connect_timeout = runtime.connect_timeout_seconds
    read_timeout = runtime.read_timeout_seconds

    agent_request = build_agent_request()
    data = {
        "flow_id": flow_id,
        "uid": "AG00_Zhiyan_Main",
        "parameters": {
            "request_json": json.dumps(agent_request, ensure_ascii=False),
            "AGENT_USER_INPUT": agent_request["user_query"],
        },
        "ext": {"bot_id": "AG00_Zhiyan_Main", "caller": "workflow"},
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "Authorization": f"Bearer {api_key}:{api_secret}",
    }
    request_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    conn: http.client.HTTPSConnection | None = None
    try:
        conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=connect_timeout,
                                           context=ssl.create_default_context())
        request_body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        conn.request("POST", request_path, request_body, headers, encode_chunked=True)
        conn.sock.settimeout(read_timeout) if conn.sock else None
        response = conn.getresponse()
        raw = response.readline()
        http_status = response.status
    except (socket.timeout, TimeoutError):
        emit("api_gate", mode=mode, call_state="failed", response_parseable=False,
             contract_valid=False, failure_category="network_timeout")
        return 3
    except (OSError, http.client.HTTPException, ssl.SSLError):
        emit("api_gate", mode=mode, call_state="failed", response_parseable=False,
             contract_valid=False, failure_category="network_error")
        return 3
    finally:
        if conn is not None:
            conn.close()

    if not 200 <= http_status < 300:
        emit("api_gate", mode=mode, call_state="http_failed", http_status=http_status,
             response_parseable=False, contract_valid=False, failure_category="http_non_2xx")
        return 4
    try:
        outer_response = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        emit("api_gate", mode=mode, call_state="http_success", http_status=http_status,
             response_parseable=False, contract_valid=False, failure_category="json_parse_failed")
        return 5
    agent_response = find_agent_response(outer_response)
    if agent_response is None:
        business = outer_business_diagnostic(outer_response)
        emit("api_gate", mode=mode, call_state="http_success", http_status=http_status,
             response_parseable=True, contract_valid=False,
             failure_category=business["workflow_failure_category"],
             workflow_business_code=business["workflow_business_code"],
             workflow_message_preview=business["workflow_message_preview"],
             workflow_output_path=business["workflow_output_path"],
             workflow_output_length=business["workflow_output_length"],
             outer_response_structure=response_structure(outer_response))
        return 6
    checks = validate_agent_response(agent_response)
    contract_valid = all(passed for _, passed in checks)
    summary = result_summary(agent_response)
    emit("api_gate", mode=mode, call_state="http_success", http_status=http_status,
         response_parseable=True, contract_valid=contract_valid,
         failure_category=None if contract_valid else "contract_validation_failed",
         contract_checks=[{"check": name, "passed": passed} for name, passed in checks], **summary)
    return 0 if contract_valid else 6


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the redacted AG01 real API gate.")
    parser.add_argument("--negative", action="store_true",
                        help="Use an in-memory invalid temporary flow_id; do not alter .env.")
    args = parser.parse_args()
    return run_gate(args.negative)


if __name__ == "__main__":
    sys.exit(main())
