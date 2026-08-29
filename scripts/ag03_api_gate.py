#!/usr/bin/env python3
"""Run one real, redacted API gate for the published AG03 workflow.

Without ``--real`` this program makes no network request. The real path is a
single non-streaming POST using the request shape proven by the AG01/AG02
Gates. It never prints configuration values, identifiers, request/response
JSON, summary text, or the Xingchen outer envelope.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import ssl
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import Settings, get_settings  # noqa: E402
from app.schemas.agent import AgentRequest, AgentResponse  # noqa: E402
from app.schemas.enums import TaskType  # noqa: E402


EVENT = "p6_02_ag03_api_gate"
EXPECTED_AGENT_ID = "AG03_ResultValidation"
EXPECTED_TASK_TYPE = TaskType.RESULT_VALIDATION
AG03_REQUIRED_VARIABLE_NAMES = (
    "XINGCHEN_WORKFLOW_API_BASE",
    "XINGCHEN_API_KEY",
    "XINGCHEN_API_SECRET",
    "AG03_FLOW_ID",
)
WORKFLOW_OUTPUT_STATUSES = {"success", "partial_success"}


def build_agent_request() -> AgentRequest:
    """Build a fully fictional, in-memory section-13 request with section-30.1 payload."""
    created_at = datetime.now(timezone.utc)
    project_id = "PRJ-P6-AG03-GATE-001"
    return AgentRequest(
        schema_version="1.0.0",
        request_id="REQ-P6-AG03-GATE-001",
        trace_id="TRC-P6-AG03-GATE-001",
        project_id=project_id,
        base_project_version=1,
        session_id="p6-ag03-api-gate",
        task_type=EXPECTED_TASK_TYPE,
        user_query="请对虚构的脱敏演示结果执行客观比较与假设验证。",
        input_files=[],
        context_snapshot={
            "project_id": project_id,
            "project_version": 1,
            "project_stage": "result_analysis",
            "research_topic": "脱敏图像分割演示结果分析",
            "research_background_summary": "仅用于验证已发布工作流的虚构脱敏演示上下文。",
            "selected_object_refs": {
                "research_question_ids": [],
                "innovation_ids": [],
                "hypothesis_ids": ["HYP-P6-GATE-001"],
                "experiment_plan_ids": ["PLAN-P6-GATE-001"],
                "result_ids": ["RES-P6-GATE-001"],
            },
            "relevant_objects": {
                "hypotheses": [
                    {
                        "hypothesis_id": "HYP-P6-GATE-001",
                        "confirmation_status": "user_confirmed",
                        "content_nature": "user_confirmation",
                        "demo_only": True,
                    }
                ],
                "experiment_plans": [
                    {
                        "experiment_plan_id": "PLAN-P6-GATE-001",
                        "confirmation_status": "user_confirmed",
                        "content_nature": "user_confirmation",
                        "demo_only": True,
                    }
                ],
                "evaluation_metrics": [
                    {
                        "metric_id": "MET-P6-GATE-001",
                        "confirmation_status": "user_confirmed",
                        "content_nature": "user_confirmation",
                        "demo_only": True,
                    }
                ],
            },
            "known_constraints": ["仅使用脱敏演示数据", "不得夸大单项指标差异"],
            "pending_confirmations": [],
        },
        payload={
            "hypothesis_ids": ["HYP-P6-GATE-001"],
            "experiment_plan_id": "PLAN-P6-GATE-001",
            "result_file_refs": [],
            "structured_results": [
                {
                    "result_id": "RES-P6-GATE-001",
                    "metric_name": "dice_score",
                    "group_a_mean": 0.84,
                    "group_b_mean": 0.81,
                    "sample_size": 20,
                }
            ],
            "metric_ids": ["MET-P6-GATE-001"],
            "requested_analyses": [
                "descriptive_summary",
                "model_comparison",
                "ablation_interpretation",
                "statistical_testing",
                "visualization",
                "hypothesis_validation",
            ],
        },
        requested_output={
            "language": "zh-CN",
            "formats": ["structured_json", "summary_text"],
            "citation_required": True,
        },
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=created_at,
    )


def _missing_configuration(settings: Settings) -> list[str]:
    """Report only missing variable names, never their values or fragments."""
    values = (
        settings.xingchen_workflow_api_base,
        settings.xingchen_api_key,
        settings.xingchen_api_secret,
        settings.ag03_flow_id,
    )
    return [name for name, value in zip(AG03_REQUIRED_VARIABLE_NAMES, values, strict=True) if not value]


def _find_agent_response(value: Any, depth: int = 0) -> str | None:
    """Locate an inner response JSON string without retaining or printing the envelope."""
    if depth > 8:
        return None
    if isinstance(value, dict):
        if {"response_id", "request_id", "agent_id", "status"}.issubset(value):
            return json.dumps(value, ensure_ascii=False)
        for child in value.values():
            found = _find_agent_response(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_agent_response(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith("```"):
            candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE).strip()
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                return _find_agent_response(json.loads(candidate), depth + 1)
            except json.JSONDecodeError:
                return None
    return None


def _outer_workflow_failed(value: Any) -> bool:
    """Match Gate business-failure indicators without exposing provider values."""
    if not isinstance(value, dict):
        return False
    if isinstance(value.get("code"), int) and value["code"] != 0:
        return True
    workflow_step = value.get("workflow_step")
    node = workflow_step.get("node") if isinstance(workflow_step, dict) else None
    error_outputs = node.get("error_outputs") if isinstance(node, dict) else None
    return isinstance(error_outputs, dict) and bool(error_outputs)


def _response_matches_request(agent_request: AgentRequest, response: AgentResponse) -> bool:
    """Require the public association fields and immutable AG03 identity to match exactly."""
    return (
        response.schema_version == "1.0.0"
        and response.request_id == agent_request.request_id
        and response.trace_id == agent_request.trace_id
        and response.project_id == agent_request.project_id
        and response.base_project_version == agent_request.base_project_version
        and response.agent_id == EXPECTED_AGENT_ID
        and response.task_type is EXPECTED_TASK_TYPE
    )


def _emit(**values: Any) -> None:
    """Print only the fixed, allow-listed diagnostic schema."""
    print(json.dumps({"event": EVENT, **values}, ensure_ascii=False, sort_keys=True))


def _summary(
    *,
    call_state: str,
    transport_and_contract_pass: bool,
    workflow_output_pass: bool,
    contract_valid: bool,
    response_status: str | None,
    failure_category: str | None,
    artifacts_count: int = 0,
    memory_updates_count: int = 0,
    warnings_count: int = 0,
    errors_count: int = 0,
    missing_configuration: list[str] | None = None,
) -> dict[str, Any]:
    """Build a redacted outcome that contains neither IDs nor response content."""
    result: dict[str, Any] = {
        "mode": "real",
        "call_state": call_state,
        "transport_and_contract_pass": transport_and_contract_pass,
        "workflow_output_pass": workflow_output_pass,
        "contract_valid": contract_valid,
        "response_status": response_status,
        "failure_category": failure_category,
        "artifacts_count": artifacts_count,
        "memory_updates_count": memory_updates_count,
        "warnings_count": warnings_count,
        "errors_count": errors_count,
    }
    if missing_configuration:
        result["missing_configuration"] = missing_configuration
    return result


def run_real_gate(settings: Settings) -> int:
    """Make exactly one AG03 POST after local configuration and request validation."""
    missing_configuration = _missing_configuration(settings)
    if missing_configuration:
        _emit(**_summary(
            call_state="blocked", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="missing_configuration",
            missing_configuration=missing_configuration,
        ))
        return 2

    endpoint = settings.xingchen_workflow_api_base or ""
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or not parsed.path:
        _emit(**_summary(
            call_state="blocked", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="invalid_endpoint_configuration",
        ))
        return 2

    agent_request = build_agent_request()
    body = {
        "flow_id": settings.ag03_flow_id,
        "uid": "AG00_Zhiyan_Main",
        "parameters": {
            "request_json": agent_request.model_dump_json(),
            "AGENT_USER_INPUT": agent_request.user_query,
        },
        "ext": {"bot_id": "AG00_Zhiyan_Main", "caller": "workflow"},
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "Authorization": f"Bearer {settings.xingchen_api_key}:{settings.xingchen_api_secret}",
    }
    request_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    connection: http.client.HTTPSConnection | None = None
    try:
        connection = http.client.HTTPSConnection(
            parsed.hostname,
            parsed.port or 443,
            timeout=settings.xingchen_connect_timeout_seconds,
            context=ssl.create_default_context(),
        )
        connection.request("POST", request_path, json.dumps(body, ensure_ascii=False).encode("utf-8"), headers, encode_chunked=True)
        if connection.sock is not None:
            connection.sock.settimeout(settings.xingchen_read_timeout_seconds)
        http_response = connection.getresponse()
        raw_response = http_response.readline()
        http_status = http_response.status
    except (socket.timeout, TimeoutError):
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="network_timeout",
        ))
        return 3
    except (OSError, http.client.HTTPException, ssl.SSLError):
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="network_error",
        ))
        return 3
    finally:
        if connection is not None:
            connection.close()

    if not 200 <= http_status < 300:
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="http_non_2xx",
        ))
        return 4
    try:
        outer_response = json.loads(raw_response.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="outer_json_invalid",
        ))
        return 5
    if _outer_workflow_failed(outer_response):
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="workflow_business_error",
        ))
        return 6

    response_json = _find_agent_response(outer_response)
    if response_json is None:
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="agent_response_missing",
        ))
        return 6
    try:
        agent_response = AgentResponse.model_validate_json(response_json)
    except ValueError:
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="agent_response_invalid",
        ))
        return 6
    if not _response_matches_request(agent_request, agent_response):
        _emit(**_summary(
            call_state="failed", transport_and_contract_pass=False, workflow_output_pass=False,
            contract_valid=False, response_status=None, failure_category="response_correlation_mismatch",
        ))
        return 6

    response_status = agent_response.status.value
    _emit(**_summary(
        call_state="success",
        transport_and_contract_pass=True,
        workflow_output_pass=response_status in WORKFLOW_OUTPUT_STATUSES,
        contract_valid=True,
        response_status=response_status,
        failure_category=(None if response_status in WORKFLOW_OUTPUT_STATUSES else "input_conditions_incomplete"),
        artifacts_count=len(agent_response.artifacts),
        memory_updates_count=len(agent_response.memory_updates),
        warnings_count=len(agent_response.warnings),
        errors_count=len(agent_response.errors),
    ))
    return 0 if response_status in WORKFLOW_OUTPUT_STATUSES else 7


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one redacted real AG03 API Gate.")
    parser.add_argument("--real", action="store_true", help="Allow exactly one real AG03 workflow call.")
    args = parser.parse_args(argv)
    if not args.real:
        _emit(
            mode="offline",
            call_state="not_called",
            transport_and_contract_pass=False,
            workflow_output_pass=False,
            contract_valid=False,
            response_status=None,
            failure_category="real_flag_required",
            artifacts_count=0,
            memory_updates_count=0,
            warnings_count=0,
            errors_count=0,
        )
        return 0
    return run_real_gate(get_settings())


if __name__ == "__main__":
    sys.exit(main())
