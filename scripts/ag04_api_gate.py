#!/usr/bin/env python3
"""Run one real, redacted API gate for the published AG04 workflow.

Without ``--real`` this program makes no network request. The real path is a
single non-streaming POST using the request shape proven by the AG01--AG03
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


EVENT = "p6_03_ag04_api_gate"
EXPECTED_AGENT_ID = "AG04_AcademicOutput"
EXPECTED_AGENT_VERSION = "0.2.0-dev"
EXPECTED_TASK_TYPE = TaskType.ACADEMIC_OUTPUT
AG04_REQUIRED_VARIABLE_NAMES = (
    "XINGCHEN_WORKFLOW_API_BASE",
    "XINGCHEN_API_KEY",
    "XINGCHEN_API_SECRET",
    "AG04_FLOW_ID",
)
WORKFLOW_OUTPUT_STATUSES = {"success", "partial_success"}


def build_agent_request() -> AgentRequest:
    """Build a fully fictional, in-memory section-13 request with section-31.1 payload."""
    created_at = datetime.now(timezone.utc)
    project_id = "PRJ-P6-AG04-GATE-001"
    return AgentRequest(
        schema_version="1.0.0",
        request_id="REQ-P6-AG04-GATE-001",
        trace_id="TRC-P6-AG04-GATE-001",
        project_id=project_id,
        base_project_version=1,
        session_id="p6-ag04-api-gate",
        task_type=EXPECTED_TASK_TYPE,
        user_query="请基于用户已确认的虚构演示对象整理学术结果与讨论草稿结构。",
        input_files=[],
        context_snapshot={
            "project_id": project_id,
            "project_version": 1,
            "project_stage": "academic_output",
            "research_topic": "脱敏图像分割演示学术成果整理",
            "research_background_summary": "仅用于验证已发布工作流的虚构脱敏演示上下文。",
            "selected_object_refs": {
                "research_question_ids": ["RQ-P6-GATE-001"],
                "innovation_ids": ["INN-P6-GATE-001"],
                "hypothesis_ids": [],
                "experiment_plan_ids": ["PLAN-P6-GATE-001"],
                "result_ids": [],
            },
            "relevant_objects": {
                "research_questions": [
                    {"research_question_id": "RQ-P6-GATE-001", "confirmation_status": "user_confirmed", "demo_only": True}
                ],
                "candidate_innovations": [
                    {"innovation_id": "INN-P6-GATE-001", "confirmation_status": "user_confirmed", "demo_only": True}
                ],
                "experiment_plans": [
                    {"experiment_plan_id": "PLAN-P6-GATE-001", "confirmation_status": "user_confirmed", "demo_only": True}
                ],
                "conclusions": [
                    {"conclusion_id": "CON-P6-GATE-001", "confirmation_status": "user_confirmed", "demo_only": True}
                ],
            },
            "known_constraints": ["仅使用脱敏演示对象", "AI草稿必须人工复核"],
            "pending_confirmations": [],
        },
        payload={
            "target_material_type": "results_and_discussion",
            "target_language": "zh-CN",
            "target_style": "academic_concise",
            "source_object_ids": [
                "RQ-P6-GATE-001",
                "INN-P6-GATE-001",
                "PLAN-P6-GATE-001",
                "CON-P6-GATE-001",
            ],
            "allowed_source_statuses": [
                "user_confirmed",
                "expert_confirmed",
                "validated",
                "partially_supported",
            ],
            "citation_style": "placeholder",
            "required_outputs": [
                "outline",
                "section_draft",
                "figure_captions",
                "citation_audit",
                "faithfulness_report",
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
        settings.ag04_flow_id,
    )
    return [name for name, value in zip(AG04_REQUIRED_VARIABLE_NAMES, values, strict=True) if not value]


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
        # Xingchen may append presentation-oriented summary/status lines after
        # the workflow's JSON response. Decode exactly the first JSON value and
        # deliberately ignore only that trailing presentation text.
        try:
            decoded, _ = json.JSONDecoder().raw_decode(candidate)
        except json.JSONDecodeError:
            return None
        return _find_agent_response(decoded, depth + 1)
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
    """Require the public association fields and immutable AG04 identity to match exactly."""
    return (
        response.schema_version == "1.0.0"
        and response.request_id == agent_request.request_id
        and response.trace_id == agent_request.trace_id
        and response.project_id == agent_request.project_id
        and response.base_project_version == agent_request.base_project_version
        and response.agent_id == EXPECTED_AGENT_ID
        and response.agent_version == EXPECTED_AGENT_VERSION
        and response.task_type is EXPECTED_TASK_TYPE
    )


def _required_audit_artifacts_present(response: AgentResponse) -> bool:
    artifact_types = {artifact.artifact_type.value for artifact in response.artifacts}
    return {"citation_audit", "faithfulness_report"}.issubset(artifact_types)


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
    required_audit_artifacts_present: bool = False,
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
        "required_audit_artifacts_present": required_audit_artifacts_present,
    }
    if missing_configuration:
        result["missing_configuration"] = missing_configuration
    return result


def run_real_gate(settings: Settings) -> int:
    """Make exactly one AG04 POST after local configuration and request validation."""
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
        "flow_id": settings.ag04_flow_id,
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
    required_artifacts_present = _required_audit_artifacts_present(agent_response)
    workflow_output_pass = (
        response_status in WORKFLOW_OUTPUT_STATUSES and required_artifacts_present
    )
    _emit(**_summary(
        call_state="success",
        transport_and_contract_pass=True,
        workflow_output_pass=workflow_output_pass,
        contract_valid=True,
        response_status=response_status,
        failure_category=(
            None
            if workflow_output_pass
            else (
                "missing_required_audit_artifact"
                if response_status in WORKFLOW_OUTPUT_STATUSES
                else "input_conditions_incomplete"
            )
        ),
        artifacts_count=len(agent_response.artifacts),
        memory_updates_count=len(agent_response.memory_updates),
        warnings_count=len(agent_response.warnings),
        errors_count=len(agent_response.errors),
        required_audit_artifacts_present=required_artifacts_present,
    ))
    return 0 if workflow_output_pass else 7


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one redacted real AG04 API Gate.")
    parser.add_argument("--real", action="store_true", help="Allow exactly one real AG04 workflow call.")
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
