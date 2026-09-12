#!/usr/bin/env python3
"""P4-3: one real, redacted AG01 integration verification.

Reuses the P4-1 request-preparation service and the P4-2 XingchenAg01Client
adapter to perform exactly one real AG01 call. No database, ProjectMemory,
pending_updates, agent_traces, or FastAPI are touched. No credential, endpoint,
Flow ID, request, response, or response_json value is ever printed.

Exit codes for the ``--real`` path:
    0  full success (transport_and_contract_pass and workflow_output_pass)
    2  blocked before any network call (missing config or preparation not ready)
    3  transport/contract passed but no workflow output was produced
       (response_status was need_user_input, failed, blocked, or another non-output value)
    4  transport/contract failed (timeout, transport, schema, correlation, business)

Without ``--real`` the script prints a safe offline notice and exits 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.adapters.xingchen.ag01_client import (  # noqa: E402
    XingchenAg01Client,
    XingchenAg01Config,
    XingchenCallState,
)
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.ids import generate_project_id  # noqa: E402
from app.schemas.ag01 import RequestPreparationStatus  # noqa: E402
from app.schemas.entry import Ag00UserInput  # noqa: E402
from app.schemas.enums import ProjectStage, TaskType  # noqa: E402
from app.schemas.project import (  # noqa: E402
    ProjectContextSnapshot,
    ProjectPrivacy,
    ResearchProjectContext,
)
from app.schemas.router import RoutingInput  # noqa: E402
from app.services.request_preparation import prepare_ag01_request  # noqa: E402
from app.services.router import DeterministicRouter  # noqa: E402


EVENT = "p4_real_ag01_integration"

# Fixed, non-sensitive, file-free test input (contract section 35: no real PII
# and no un-deidentified patient/student material).
TEST_SESSION_ID = "p4-3-real-ag01-integration"
TEST_PROJECT_NAME = "P4-3受控集成验证项目"
TEST_OWNER = "P4-3验证"
TEST_DOMAIN = ["医学图像分析"]
TEST_USER_QUERY = "请围绕小样本腹部 MRI 骨骼肌分割方法研究，识别可验证的研究问题与候选创新方向。"
TEST_RESEARCH_TOPIC = "小样本腹部 MRI 骨骼肌分割方法研究"
TEST_RESEARCH_BACKGROUND = (
    "项目使用已脱敏的研究样例，拟比较多序列信息对骨骼肌分割稳定性的影响，"
    "并需要梳理研究空白与候选创新。"
)
TEST_RESEARCH_OBJECTIVE = "形成可验证的研究问题与候选创新方向"
TEST_RESEARCH_CONSTRAINTS = ["仅使用脱敏项目材料", "关键结论需要证据支持"]
TEST_REQUESTED_TASKS = [
    "literature_evidence",
    "method_comparison",
    "research_gap",
    "candidate_innovations",
]

WORKFLOW_OUTPUT_STATUSES = {"success", "partial_success"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def build_runtime_config(settings: Settings) -> XingchenAg01Config:
    """Map shared Settings into the P4-2 adapter config without exposing values."""
    return XingchenAg01Config(
        api_base=settings.xingchen_workflow_api_base,
        api_key=settings.xingchen_api_key,
        api_secret=settings.xingchen_api_secret,
        flow_id=settings.ag01_flow_id,
    )


def build_project_context(project_id: str) -> ResearchProjectContext:
    """Build an in-memory project context; no database access happens here."""
    now = _utc_now()
    return ResearchProjectContext(
        schema_version="1.0.0",
        project_id=project_id,
        project_version=1,
        project_name=TEST_PROJECT_NAME,
        owner_display_name=TEST_OWNER,
        research_domain=TEST_DOMAIN,
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        project_status="active",
        created_at=now,
        updated_at=now,
        research_topic=TEST_RESEARCH_TOPIC,
        research_background=TEST_RESEARCH_BACKGROUND,
        research_objective=TEST_RESEARCH_OBJECTIVE,
        research_constraints=TEST_RESEARCH_CONSTRAINTS,
        input_files=[],
        privacy=ProjectPrivacy(
            contains_sensitive_data=False,
            deidentification_confirmed=True,
            blocked_fields=[],
        ),
    )


def build_context_snapshot(project_id: str) -> ProjectContextSnapshot:
    """Build the matching minimal snapshot used by request preparation."""
    return ProjectContextSnapshot(
        project_id=project_id,
        project_version=1,
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        research_topic=TEST_RESEARCH_TOPIC,
        research_background_summary=TEST_RESEARCH_BACKGROUND,
        known_constraints=TEST_RESEARCH_CONSTRAINTS,
    )


def build_user_input(project_id: str) -> Ag00UserInput:
    """Build the section-27.1 user entry with no files."""
    return Ag00UserInput(
        user_query=TEST_USER_QUERY,
        project_id=project_id,
        session_id=TEST_SESSION_ID,
        input_files=[],
        requested_language="zh-CN",
    )


def build_routing_input(project_id: str) -> RoutingInput:
    """Build the already-classified routing input for the deterministic Router."""
    return RoutingInput(
        task_type=TaskType.RESEARCH_INSIGHT,
        project_id=project_id,
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        research_topic=TEST_RESEARCH_TOPIC,
        research_background=TEST_RESEARCH_BACKGROUND,
        has_parseable_document=False,
        requested_tasks=TEST_REQUESTED_TASKS,
    )


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _base_summary(
    *,
    call_state: str,
    transport_and_contract_pass: bool,
    workflow_output_pass: bool,
    contract_valid: bool,
    response_status: str | None,
    failure_code: str | None,
    response_id_prefix_valid: bool,
    request_trace_project_correlated: bool,
    artifacts_count: int,
    memory_updates_count: int,
    warnings_count: int,
    errors_count: int,
    missing_fields: list[str] | None = None,
    missing_configuration: list[str] | None = None,
) -> dict:
    payload: dict = {
        "event": EVENT,
        "mode": "real",
        "call_state": call_state,
        "transport_and_contract_pass": transport_and_contract_pass,
        "workflow_output_pass": workflow_output_pass,
        "contract_valid": contract_valid,
        "response_status": response_status,
        "failure_code": failure_code,
        "response_id_prefix_valid": response_id_prefix_valid,
        "request_trace_project_correlated": request_trace_project_correlated,
        "artifacts_count": artifacts_count,
        "memory_updates_count": memory_updates_count,
        "warnings_count": warnings_count,
        "errors_count": errors_count,
    }
    if missing_fields:
        payload["missing_fields"] = missing_fields
    if missing_configuration:
        payload["missing_configuration"] = missing_configuration
    return payload


def _first_error_code(errors) -> str | None:
    """Return only the public ErrorCode value, never the message."""
    for error in errors:
        code = getattr(error, "error_code", None)
        if code is not None:
            return code.value if hasattr(code, "value") else str(code)
    return None


def _deduped_fields(errors) -> list[str]:
    """Return safe field-name paths only; never message text or values."""
    fields: set[str] = set()
    for error in errors:
        field = getattr(error, "field", None)
        if field:
            fields.add(field)
    return sorted(fields)


def run_real_integration(settings: Settings) -> int:
    """Perform exactly one real AG01 call using P4-1 preparation and the P4-2 adapter."""
    runtime_config = build_runtime_config(settings)

    # 1. Local configuration gate: report only missing variable names.
    missing_configuration = list(settings.ag01_missing_variable_names())
    if missing_configuration:
        _emit(_base_summary(
            call_state="blocked",
            transport_and_contract_pass=False,
            workflow_output_pass=False,
            contract_valid=False,
            response_status=None,
            failure_code=None,
            response_id_prefix_valid=False,
            request_trace_project_correlated=False,
            artifacts_count=0,
            memory_updates_count=0,
            warnings_count=0,
            errors_count=0,
            missing_configuration=missing_configuration,
        ))
        return 2

    # 2. In-memory request preparation; no database is touched.
    project_id = generate_project_id()
    project_context = build_project_context(project_id)
    context_snapshot = build_context_snapshot(project_id)
    user_input = build_user_input(project_id)
    router_decision = DeterministicRouter().decide(build_routing_input(project_id))
    preparation = prepare_ag01_request(user_input, project_context, context_snapshot, router_decision)

    if preparation.status is not RequestPreparationStatus.READY or preparation.agent_request is None:
        call_state = (
            "blocked"
            if preparation.status is RequestPreparationStatus.BLOCKED
            else "blocked"
        )
        _emit(_base_summary(
            call_state=call_state,
            transport_and_contract_pass=False,
            workflow_output_pass=False,
            contract_valid=False,
            response_status=None,
            failure_code=_first_error_code(preparation.errors),
            response_id_prefix_valid=False,
            request_trace_project_correlated=False,
            artifacts_count=0,
            memory_updates_count=0,
            warnings_count=0,
            errors_count=len(preparation.errors),
            missing_fields=_deduped_fields(preparation.errors),
        ))
        return 2

    # 3. Exactly one network call through the P4-2 adapter.
    timeout = httpx.Timeout(
        connect=settings.xingchen_connect_timeout_seconds,
        read=settings.xingchen_read_timeout_seconds,
        write=settings.xingchen_read_timeout_seconds,
        pool=settings.xingchen_connect_timeout_seconds,
    )
    with httpx.Client(timeout=timeout) as http_client:
        adapter = XingchenAg01Client(config=runtime_config, http_client=http_client)
        result = adapter.invoke(preparation.agent_request)

    if result.call_state is XingchenCallState.SUCCESS and result.agent_response is not None:
        response = result.agent_response
        status = response.status.value
        transport_and_contract_pass = True
        workflow_output_pass = status in WORKFLOW_OUTPUT_STATUSES
        response_id_prefix_valid = response.response_id.startswith("RSP-")
        request_trace_project_correlated = (
            response.request_id == preparation.agent_request.request_id
            and response.trace_id == preparation.agent_request.trace_id
            and response.project_id == preparation.agent_request.project_id
        )
        missing_fields = _deduped_fields(response.errors) if status == "need_user_input" else []
        _emit(_base_summary(
            call_state="success",
            transport_and_contract_pass=transport_and_contract_pass,
            workflow_output_pass=workflow_output_pass,
            contract_valid=True,
            response_status=status,
            failure_code=None,
            response_id_prefix_valid=response_id_prefix_valid,
            request_trace_project_correlated=request_trace_project_correlated,
            artifacts_count=len(response.artifacts),
            memory_updates_count=len(response.memory_updates),
            warnings_count=len(response.warnings),
            errors_count=len(response.errors),
            missing_fields=missing_fields,
        ))
        return 0 if workflow_output_pass else 3

    if result.call_state is XingchenCallState.BLOCKED:
        _emit(_base_summary(
            call_state="blocked",
            transport_and_contract_pass=False,
            workflow_output_pass=False,
            contract_valid=False,
            response_status=None,
            failure_code=_first_error_code(result.errors),
            response_id_prefix_valid=False,
            request_trace_project_correlated=False,
            artifacts_count=0,
            memory_updates_count=0,
            warnings_count=0,
            errors_count=len(result.errors),
        ))
        return 2

    # XingchenCallState.FAILED
    _emit(_base_summary(
        call_state="failed",
        transport_and_contract_pass=False,
        workflow_output_pass=False,
        contract_valid=False,
        response_status=None,
        failure_code=_first_error_code(result.errors),
        response_id_prefix_valid=False,
        request_trace_project_correlated=False,
        artifacts_count=0,
        memory_updates_count=0,
        warnings_count=0,
        errors_count=len(result.errors),
    ))
    return 4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run exactly one real, redacted AG01 integration verification."
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="Allow exactly one real AG01 network call. Without it, no network is used.",
    )
    args = parser.parse_args(argv)
    if not args.real:
        _emit({
            "event": EVENT,
            "mode": "offline",
            "call_state": "not_called",
            "message": "No network call was made; pass --real to allow exactly one.",
        })
        return 0
    return run_real_integration(get_settings())


if __name__ == "__main__":
    sys.exit(main())
