#!/usr/bin/env python3
"""Run redacted AG03/AG04 SSE acceptance cases against published workflows."""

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
from app.services.demo_agents import (  # noqa: E402
    AG03_GOLDEN_RESULT_VALUES,
    build_direct_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)


def _rows() -> list[dict]:
    return [
        {
            "experiment_id": experiment_id,
            "metric_name": "Dice",
            "value": value,
            "case_id": f"CASE-{experiment_id}-{index:02d}",
        }
        for experiment_id, values in AG03_GOLDEN_RESULT_VALUES.items()
        for index, value in enumerate(values, 1)
    ]


def _ag03_requests():
    rows = _rows()
    return [
        (
            "ag03_descriptive",
            build_standalone_ag03_request(
                session_id="r5-ag03-descriptive",
                user_query="请对三组脱敏演示 Dice 结果进行描述性汇总和客观比较。",
                analysis_mode="descriptive",
                hypothesis=None,
                experiment_description=None,
                structured_results=rows,
            ),
        ),
        (
            "ag03_hypothesis_validation",
            build_standalone_ag03_request(
                session_id="r5-ag03-hypothesis",
                user_query="请检验完整方法相对基线的 Dice 提升，并说明统计支持边界。",
                analysis_mode="hypothesis_validation",
                hypothesis="完整方法的 Dice 高于基线。",
                experiment_description="同一批脱敏案例上的基线、完整方法和消融方法配对比较。",
                structured_results=rows,
            ),
        ),
    ]


def _ag04_request():
    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    results = [
        {
            "result_id": f"RES-AG04-{index:03d}",
            "experiment_id": row["experiment_id"],
            "metric_id": "MET-AG04-DICE",
            "metric_name": "Dice",
            "value": row["value"],
            "case_id": row["case_id"],
            "object_status": "validated",
            "confirmation_status": "validated",
            "demo_only": True,
        }
        for index, row in enumerate(_rows(), 1)
    ]
    result_ids = [item["result_id"] for item in results]
    return build_direct_agent_request(
        spec,
        user_query="请基于已确认的脱敏结果和结论生成结果与讨论草稿，并输出引用审计和来源忠实度报告。",
        session_id="r5-ag04-faithfulness",
        selected_context={
            "selected_object_refs": {"result_ids": result_ids},
            "relevant_objects": {
                "results": results,
                "conclusions": [{
                    "conclusion_id": "CON-AG04-001",
                    "statement": "完整方法的演示 Dice 高于基线，结论仅适用于本组脱敏案例。",
                    "result_ids": result_ids,
                    "support_status": "partially_supported",
                    "object_status": "partially_supported",
                    "confirmation_status": "partially_supported",
                    "demo_only": True,
                }],
            },
        },
    )


def _invoke(case: str, agent_key: str, request) -> dict:
    settings = get_settings()
    spec = get_demo_agent_spec(agent_key)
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
                flow_id=getattr(settings, spec.flow_setting_name),
                expected_agent_id=spec.agent_id,
                expected_task_type=spec.task_type,
                workflow_uid="AG00_Zhiyan_Main",
                bot_id=spec.bot_id,
                use_streaming_workflow_api=True,
            ),
            transport,
        )
        call = client.invoke(request)
    elapsed = round(time.monotonic() - started, 2)
    response = call.agent_response
    artifact_types = sorted(
        artifact.artifact_type.value for artifact in response.artifacts
    ) if response else []
    success_status = response is not None and response.status.value in {"success", "partial_success"}
    required_artifacts = (
        {"citation_audit", "faithfulness_report"}.issubset(artifact_types)
        if agent_key == "ag04" else True
    )
    return {
        "case": case,
        "agent": agent_key.upper(),
        "streaming": True,
        "call_state": call.call_state.value,
        "http_status": call.http_status,
        "failure_category": call.failure_category.value if call.failure_category else None,
        "contract_valid": response is not None and all((call.correlation_checks or {}).values()),
        "response_status": response.status.value if response else None,
        "agent_version": response.agent_version if response else None,
        "artifact_count": len(response.artifacts) if response else 0,
        "artifact_types": artifact_types,
        "evidence_count": len(response.evidence) if response else 0,
        "memory_update_count": len(response.memory_updates) if response else 0,
        "warning_count": len(response.warnings) if response else 0,
        "error_count": len(response.errors) if response else len(call.errors),
        "required_audit_artifacts_present": required_artifacts,
        "passed": call.call_state.value == "success" and success_status and required_artifacts,
        "elapsed_seconds": elapsed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    cases = [
        *[(name, "ag03", request) for name, request in _ag03_requests()],
        ("ag04_source_faithfulness", "ag04", _ag04_request()),
    ]
    results = []
    for name, agent_key, request in cases:
        result = _invoke(name, agent_key, request)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True), flush=True)
    report = {
        "scope": "R5.4 and R5.5 published workflow streaming acceptance",
        "contains_secrets_or_raw_content": False,
        "all_passed": all(item["passed"] for item in results),
        "results": results,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
