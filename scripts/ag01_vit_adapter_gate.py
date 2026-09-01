#!/usr/bin/env python3
"""Run one controlled AG01 adapter Gate with a platform-validated quick input.

The script never sends a request unless ``--real`` is supplied.  Its persisted
result is an allow-listed, redacted SQLite summary under ``data/`` (which is
Git-ignored); it contains no request body, response body, vendor envelope,
identifier values, endpoint, flow identifier, or credential material.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_hex
from typing import Any

import httpx


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.adapters.xingchen.ag01_client import (  # noqa: E402
    XingchenAg01Client,
    XingchenAg01Config,
    XingchenCallState,
)
from app.core.config import Settings  # noqa: E402
from app.schemas.agent import AgentRequest  # noqa: E402
from app.schemas.enums import ResponseStatus, TaskType  # noqa: E402


WORKFLOW_OUTPUT_STATUSES = {
    ResponseStatus.SUCCESS,
    ResponseStatus.PARTIAL_SUCCESS,
}


def _build_request() -> AgentRequest:
    """Build the platform-validated ``research_gap`` request without local reads."""
    return AgentRequest.model_validate(
        {
            "schema_version": "1.0.0",
            "request_id": "REQ-AG01-FAST-GATE-001",
            "trace_id": "TRC-AG01-FAST-GATE-001",
            "project_id": "PRJ-AG01-FAST-GATE-001",
            "base_project_version": 1,
            "session_id": "SESSION-AG01-FAST-GATE-001",
            "task_type": TaskType.RESEARCH_INSIGHT,
            "user_query": "请仅基于一篇可核查文献，梳理其方法、实验数据集和结果，并明确当前证据不能支持哪些结论。",
            "input_files": [],
            "context_snapshot": {
                "project_stage": "research_positioning",
                "research_background_summary": "本次仅进行单篇文献证据链路调试，不形成领域整体结论。",
                "known_constraints": [
                    "最多处理一个候选来源",
                    "只使用可访问摘要或正文中的事实",
                    "证据不足时必须返回partial_success，不得补充推断",
                ],
                "relevant_objects": {},
                "pending_confirmations": [],
                "selected_object_refs": {},
            },
            "payload": {
                "research_topic": "Image retrieval based on self-ensemble Vision Transformer 的方法与证据边界",
                "research_background": (
                    "仅验证单篇研究从候选来源、核验、EvidenceItem、Claim、Research Status 到 "
                    "Research Gap 的完整链路。不得将图像检索研究外推为自然图像分类领域结论。"
                ),
                "requested_tasks": ["research_gap"],
                "existing_ideas": [],
                "focus_questions": [
                    "该研究实际报告了哪些方法、实验数据集和结果，以及当前证据不能支持哪些更广泛结论？",
                ],
                "research_constraints": [
                    "候选来源最多一个",
                    "研究问题最多一个",
                    "不得生成CandidateInnovation",
                    "不得形成领域整体研究现状结论",
                ],
                "knowledge_base_scope": [],
                "uploaded_document_refs": [],
            },
            "requested_output": {
                "language": "zh-CN",
                "formats": ["structured_json", "summary_text"],
                "citation_required": True,
            },
            "caller": {
                "agent_id": "AG00_Zhiyan_Main",
                "agent_version": "0.2.0-dev",
            },
            "created_at": "2026-08-26T09:00:00+08:00",
        }
    )


def _runtime_config(settings: Settings) -> XingchenAg01Config:
    """Map Settings to the injected adapter configuration without returning its values."""
    return XingchenAg01Config(
        api_base=settings.xingchen_workflow_api_base,
        api_key=settings.xingchen_api_key,
        api_secret=settings.xingchen_api_secret,
        flow_id=settings.ag01_flow_id,
    )


def _first_error_code(errors: list[Any]) -> str | None:
    """Return only a public error-code value, never an error message or response text."""
    for error in errors:
        error_code = getattr(error, "error_code", None)
        if error_code is not None:
            return error_code.value if hasattr(error_code, "value") else str(error_code)
    return None


def _safe_summary(result: Any) -> dict[str, Any]:
    """Reduce the adapter result to stable non-sensitive Gate evidence."""
    response = result.agent_response
    failure_category = (
        result.failure_category.value
        if result.failure_category is not None
        else None
    )
    http_status = result.http_status
    if result.call_state is XingchenCallState.SUCCESS and response is not None:
        workflow_output_pass = response.status in WORKFLOW_OUTPUT_STATUSES
        return {
            "call_state": "success",
            "contract_valid": True,
            "transport_and_contract_pass": True,
            "workflow_output_pass": workflow_output_pass,
            "response_status": response.status.value,
            "failure_code": None,
            "failure_category": None,
            "http_status": http_status,
            "artifacts_count": len(response.artifacts),
            "memory_updates_count": len(response.memory_updates),
            "warnings_count": len(response.warnings),
            "errors_count": len(response.errors),
        }
    return {
        "call_state": result.call_state.value,
        "contract_valid": False,
        "transport_and_contract_pass": False,
        "workflow_output_pass": False,
        "response_status": None,
        "failure_code": _first_error_code(result.errors),
        "failure_category": failure_category,
        "http_status": http_status,
        "artifacts_count": 0,
        "memory_updates_count": 0,
        "warnings_count": 0,
        "errors_count": len(result.errors),
    }


def _persist_summary(summary: dict[str, Any]) -> Path:
    """Persist only the allow-listed summary in a Git-ignored SQLite file."""
    data_dir = PROJECT_ROOT / "data"
    data_dir.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    summary_path = data_dir / f"ag01_vit_adapter_gate_{timestamp}_{token_hex(3)}.db"
    with sqlite3.connect(summary_path) as connection:
        connection.execute(
            "CREATE TABLE gate_summary (summary_json TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO gate_summary (summary_json) VALUES (?)",
            (json.dumps(summary, ensure_ascii=False, sort_keys=True),),
        )
    return summary_path


def _emit(summary: dict[str, Any]) -> None:
    """Write only the persisted-summary shape to stdout."""
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


def run_real_gate() -> int:
    """Execute exactly one adapter call.  This function is reached only via --real."""
    # Gate configuration must come from the process environment only.  This keeps
    # the controlled check from reading a local dotenv file or exposing its values.
    settings = Settings(_env_file=None)
    missing_configuration = list(settings.ag01_missing_variable_names())
    if missing_configuration:
        summary = {
            "call_state": "blocked",
            "contract_valid": False,
            "transport_and_contract_pass": False,
            "workflow_output_pass": False,
            "response_status": None,
            "failure_code": "E300_AGENT_UNAVAILABLE",
            "failure_category": None,
            "http_status": None,
            "artifacts_count": 0,
            "memory_updates_count": 0,
            "warnings_count": 0,
            "errors_count": 1,
        }
        _persist_summary(summary)
        _emit(summary)
        return 2

    timeout = httpx.Timeout(
        connect=settings.xingchen_connect_timeout_seconds,
        read=settings.xingchen_read_timeout_seconds,
        write=settings.xingchen_read_timeout_seconds,
        pool=settings.xingchen_connect_timeout_seconds,
    )
    with httpx.Client(timeout=timeout) as http_client:
        client = XingchenAg01Client(
            config=_runtime_config(settings),
            http_client=http_client,
        )
        result = client.invoke(_build_request())

    summary = _safe_summary(result)
    _persist_summary(summary)
    _emit(summary)
    if summary["call_state"] == "success" and summary["workflow_output_pass"]:
        return 0
    if summary["call_state"] == "blocked":
        return 2
    if summary["call_state"] == "success":
        return 3
    return 4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled AG01 ViT adapter Gate")
    parser.add_argument(
        "--real",
        action="store_true",
        help="Permit exactly one real HTTP call. Without this flag no network is used.",
    )
    args = parser.parse_args(argv)
    if not args.real:
        _emit(
            {
                "call_state": "not_called",
                "contract_valid": False,
                "transport_and_contract_pass": False,
                "workflow_output_pass": False,
                "response_status": None,
                "failure_code": None,
                "failure_category": None,
                "http_status": None,
                "artifacts_count": 0,
                "memory_updates_count": 0,
                "warnings_count": 0,
                "errors_count": 0,
            }
        )
        return 0
    return run_real_gate()


if __name__ == "__main__":
    sys.exit(main())
