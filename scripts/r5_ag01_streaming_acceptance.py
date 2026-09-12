#!/usr/bin/env python3
"""Run one redacted AG01 SSE acceptance case against the published v2.0 flow."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.adapters.xingchen.ag01_client import XingchenAg01Client, XingchenAg01Config  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.ids import generate_project_id  # noqa: E402
from app.schemas.common import AgentCaller  # noqa: E402
from app.services.demo_agents import build_demo_agent_request, get_demo_agent_spec  # noqa: E402
from scripts.ag01_real_integration import build_context_snapshot, build_project_context  # noqa: E402


SUCCESS_STATUSES = {"success", "partial_success"}


def _request(*, method_comparison_only: bool):
    spec = get_demo_agent_spec("ag01")
    assert spec is not None
    project_id = generate_project_id()
    request = build_demo_agent_request(
        spec,
        build_project_context(project_id),
        build_context_snapshot(project_id),
        session_id=(
            "r5-ag01-method-comparison-streaming"
            if method_comparison_only else "r5-ag01-dual-kb-streaming"
        ),
    )
    payload = dict(request.payload)
    if method_comparison_only:
        payload["requested_tasks"] = ["method_comparison"]
    return request.model_copy(
        update={
            "payload": payload,
            "caller": AgentCaller(
                agent_id="AG00_Zhiyan_Main",
                agent_version="0.2.0-dev",
            ),
        }
    )


def _summary(call, elapsed_seconds: float, *, method_comparison_only: bool) -> dict:
    response = call.agent_response
    artifact_types = sorted(
        artifact.artifact_type.value for artifact in response.artifacts
    ) if response else []
    contract_valid = response is not None and all((call.correlation_checks or {}).values())
    response_status = response.status.value if response else None
    return {
        "scope": "R5.8 AG01 published dual-KB streaming acceptance",
        "case": (
            "ag01_dual_kb_method_comparison"
            if method_comparison_only else "ag01_dual_kb_research_insight"
        ),
        "streaming": True,
        "contains_secrets_or_raw_business_content": False,
        "call_state": call.call_state.value,
        "http_status": call.http_status,
        "failure_category": call.failure_category.value if call.failure_category else None,
        "contract_valid": contract_valid,
        "response_status": response_status,
        "agent_version": response.agent_version if response else None,
        "artifact_count": len(response.artifacts) if response else 0,
        "artifact_types": artifact_types,
        "evidence_count": len(response.evidence) if response else 0,
        "memory_update_count": len(response.memory_updates) if response else 0,
        "warning_count": len(response.warnings) if response else 0,
        "error_count": len(response.errors) if response else len(call.errors),
        "elapsed_seconds": round(elapsed_seconds, 2),
        "passed": bool(
            call.call_state.value == "success"
            and contract_valid
            and response_status in SUCCESS_STATUSES
            and response is not None
            and bool(response.artifacts)
        ),
    }


def run_real(*, method_comparison_only: bool) -> dict:
    settings = get_settings()
    spec = get_demo_agent_spec("ag01")
    assert spec is not None
    timeout = httpx.Timeout(
        connect=settings.xingchen_connect_timeout_seconds,
        read=settings.xingchen_read_timeout_seconds,
        write=settings.xingchen_read_timeout_seconds,
        pool=settings.xingchen_connect_timeout_seconds,
    )
    started = time.monotonic()
    with httpx.Client(timeout=timeout) as transport:
        client = XingchenAg01Client(
            XingchenAg01Config(
                api_base=settings.xingchen_workflow_api_base,
                api_key=settings.xingchen_api_key,
                api_secret=settings.xingchen_api_secret,
                flow_id=settings.ag01_flow_id,
                expected_agent_id=spec.agent_id,
                expected_task_type=spec.task_type,
                bot_id=spec.bot_id,
                use_streaming_workflow_api=True,
                total_timeout_seconds=settings.ag01_execution_timeout_seconds,
            ),
            transport,
        )
        call = client.invoke(_request(method_comparison_only=method_comparison_only))
    return _summary(
        call,
        time.monotonic() - started,
        method_comparison_only=method_comparison_only,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true", help="Allow one real AG01 workflow call.")
    parser.add_argument(
        "--method-comparison-only",
        action="store_true",
        help="Request only the KB01+KB03 method-comparison branch.",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if not args.real:
        print(json.dumps({"mode": "offline", "provider_called": False}, ensure_ascii=False))
        return 0
    report = run_real(method_comparison_only=args.method_comparison_only)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
