#!/usr/bin/env python3
"""Build the redacted 15-case R5.8 acceptance matrix without extra paid calls."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx


ROOT = Path(__file__).resolve().parents[1]
RECORD_ROOT = ROOT.parent / "tiaozhanbei_research" / "record"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.adapters.xingchen.ag01_client import (  # noqa: E402
    XingchenAg01Client,
    XingchenAg01Config,
    XingchenFailureCategory,
)
from app.schemas.enums import ErrorCode, ProjectStage, TaskType  # noqa: E402
from app.schemas.router import RoutingInput  # noqa: E402
from app.services.demo_agents import (  # noqa: E402
    build_direct_agent_request,
    build_standalone_ag03_request,
    get_demo_agent_spec,
)
from app.services.router import DeterministicRouter  # noqa: E402
from app.services.specialist_tasks import prepare_specialist_task  # noqa: E402


SUCCESS_RECORDS = {
    "AG02": ("ag02_online_acceptance_20260908.json", "complete_input_case"),
    "AG03": ("r5_ag03_ag04_streaming_acceptance_20260908.json", "ag03_descriptive"),
    "AG04": ("r5_ag03_ag04_streaming_acceptance_20260908.json", "ag04_source_faithfulness"),
    "AG01": ("r5_ag01_uploaded_pdf_streaming_20260909.json", None),
}


def _read_json(filename: str) -> dict[str, Any]:
    return json.loads((RECORD_ROOT / filename).read_text(encoding="utf-8"))


def _ag00_rows() -> list[dict[str, Any]]:
    router = DeterministicRouter()
    success = router.decide(RoutingInput(
        task_type=TaskType.RESEARCH_INSIGHT,
        project_id="PRJ-R5-AG00-SUCCESS",
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        research_topic="脱敏医学图像分割研究主题",
        research_background="脱敏研究背景",
        requested_tasks=["literature_evidence"],
    ))
    need_input = router.decide(RoutingInput(task_type=TaskType.RESEARCH_INSIGHT))
    blocked = router.decide(RoutingInput(
        task_type=TaskType.ACADEMIC_OUTPUT,
        project_id="PRJ-R5-AG00-BLOCKED",
        project_stage=ProjectStage.RESULT_ANALYSIS,
    ))
    return [
        {
            "agent": "AG00",
            "category": "success",
            "mode": "offline_router",
            "provider_called": False,
            "outcome": success.decision_status.value,
            "route_target": success.route_target.value,
            "passed": success.decision_status.value == "ready" and success.suggested_next_agent == "AG01",
        },
        {
            "agent": "AG00",
            "category": "need_user_input",
            "mode": "offline_router",
            "provider_called": False,
            "outcome": need_input.decision_status.value,
            "missing_fields": need_input.missing_fields,
            "passed": need_input.decision_status.value == "need_user_input" and bool(need_input.missing_fields),
        },
        {
            "agent": "AG00",
            "category": "failure_degradation",
            "mode": "offline_stage_gate",
            "provider_called": False,
            "outcome": blocked.decision_status.value,
            "suggested_next_agent": blocked.suggested_next_agent,
            "error_codes": [item.error_code.value for item in blocked.errors],
            "passed": (
                blocked.decision_status.value == "blocked"
                and blocked.suggested_next_agent == "AG03"
                and [item.error_code.value for item in blocked.errors] == [ErrorCode.OUT_OF_SCOPE.value]
            ),
        },
    ]


def _success_row(agent: str) -> dict[str, Any]:
    filename, case_name = SUCCESS_RECORDS[agent]
    record = _read_json(filename)
    if agent == "AG02":
        item = record["complete_input_case"]
        passed = (
            item["call_state"] == "success"
            and item["contract_valid"]
            and item["response_status"] in {"success", "partial_success"}
        )
        outcome = item["response_status"]
    elif agent in {"AG03", "AG04"}:
        item = next(result for result in record["results"] if result["case"] == case_name)
        passed = bool(item["passed"])
        outcome = item["response_status"]
    else:
        item = record
        passed = bool(item["passed"])
        outcome = item["response_status"] or item["call_state"]
    return {
        "agent": agent,
        "category": "success",
        "mode": "published_workflow_streaming_sse",
        "provider_called": True,
        "source_record": filename,
        "outcome": outcome,
        "passed": passed,
    }


def _missing_input_rows() -> list[dict[str, Any]]:
    messages = {
        "ag01": "请分析这个研究方向。",
        "ag02": "请帮我设计实验。",
        "ag03": "请分析实验结果。",
        "ag04": "请撰写论文结果部分。",
    }
    rows = []
    for agent_key, message in messages.items():
        result = prepare_specialist_task(
            agent_key=agent_key,
            user_message=message,
            previous_state=None,
            project_context=None,
            selected_context=None,
            attachments=None,
        )
        rows.append({
            "agent": agent_key.upper(),
            "category": "need_user_input",
            "mode": "local_preparation",
            "provider_called": False,
            "outcome": result.status,
            "question_fields": [item["field"] for item in result.questions],
            "passed": result.status == "need_user_input" and bool(result.questions),
        })
    return rows


def _ready_request(agent_key: str):
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None
    if agent_key == "ag01":
        return build_direct_agent_request(
            spec,
            user_query="研究主题：脱敏医学图像分割。检索范围：公开文献。",
            prepared_inputs={"research_topic": "脱敏医学图像分割", "source_scope": "公开文献"},
        )
    if agent_key == "ag02":
        return build_direct_agent_request(
            spec,
            user_query="请设计脱敏图像分割实验。",
            prepared_inputs={
                "research_question": "混合模型是否提高 Dice 并控制 HD95？",
                "dataset_conditions": ["患者级划分"],
                "baselines": ["U-Net"],
                "metrics": ["Dice", "HD95"],
                "resource_constraints": ["单张 24GB GPU"],
            },
        )
    if agent_key == "ag03":
        return build_standalone_ag03_request(
            session_id="r5-failure-mock-ag03",
            user_query="请汇总脱敏结果。",
            analysis_mode="descriptive",
            hypothesis=None,
            experiment_description=None,
            structured_results=[
                {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.72},
                {"experiment_id": "hybrid", "metric_name": "Dice", "value": 0.79},
            ],
        )
    return build_direct_agent_request(
        spec,
        user_query="请整理已确认的脱敏结果。",
        selected_context={
            "selected_object_refs": {"result_ids": ["RES-R5-AG04-001"]},
            "relevant_objects": {"results": [{
                "result_id": "RES-R5-AG04-001",
                "value": 0.79,
                "object_status": "validated",
                "confirmation_status": "validated",
            }]},
        },
    )


def _controlled_timeout_row(agent_key: str) -> dict[str, Any]:
    spec = get_demo_agent_spec(agent_key)
    assert spec is not None

    def raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("controlled timeout", request=request)

    with httpx.Client(transport=httpx.MockTransport(raise_timeout)) as transport:
        call = XingchenAg01Client(
            XingchenAg01Config(
                api_base="https://mock.invalid/workflow/v1/chat/completions",
                api_key="mock",
                api_secret="mock",
                flow_id="mock",
                expected_agent_id=spec.agent_id,
                expected_task_type=spec.task_type,
                bot_id=spec.bot_id,
                use_streaming_workflow_api=True,
                total_timeout_seconds=1,
            ),
            transport,
        ).invoke(_ready_request(agent_key))
    error_codes = [item.error_code.value for item in call.errors]
    return {
        "agent": agent_key.upper(),
        "category": "failure_degradation",
        "mode": "controlled_mock_transport_timeout",
        "provider_called": False,
        "outcome": call.call_state.value,
        "failure_category": call.failure_category.value if call.failure_category else None,
        "error_codes": error_codes,
        "passed": (
            call.call_state.value == "failed"
            and call.failure_category is XingchenFailureCategory.TIMEOUT
            and error_codes == [ErrorCode.WORKFLOW_TIMEOUT.value]
        ),
    }


def _rag_comparison_summary() -> dict[str, Any]:
    """Expose the completed comparison without retaining raw prompts or output."""
    record = _read_json("r5_ag01_rag_comparison_20260909.json")
    rows = record.get("rows") if isinstance(record.get("rows"), list) else []
    enabled = [row for row in rows if row.get("variant") == "kb03_enabled"]
    disabled = [row for row in rows if row.get("variant") == "kb03_disabled"]

    def total(items: list[dict[str, Any]], field: str) -> int:
        return sum(int(item.get(field) or 0) for item in items)

    def average_elapsed(items: list[dict[str, Any]]) -> float:
        return round(
            sum(float(item.get("elapsed_seconds") or 0) for item in items) / len(items),
            2,
        ) if items else 0.0

    return {
        "status": "completed_no_measurable_rag_gain",
        "source_record": "r5_ag01_rag_comparison_20260909.json",
        "provider_calls_made_for_rag_comparison": len(rows),
        "all_calls_passed": bool(rows) and all(bool(row.get("passed")) for row in rows),
        "enabled": {
            "case_count": len(enabled),
            "evidence_total": total(enabled, "evidence_count"),
            "located_evidence_total": total(enabled, "located_evidence_count"),
            "average_elapsed_seconds": average_elapsed(enabled),
        },
        "disabled": {
            "case_count": len(disabled),
            "evidence_total": total(disabled, "evidence_count"),
            "located_evidence_total": total(disabled, "located_evidence_count"),
            "average_elapsed_seconds": average_elapsed(disabled),
        },
        "conclusion": (
            "当前KB03检索命中未满足题名、正文和定位信息的正式证据准入条件；"
            "启用KB03未增加EvidenceItem或可定位来源，且增加了调用耗时。"
        ),
        "manual_claim_audit": "未保存原始模型文本，虚假或不支持主张与人工完整性评分不作推断。",
    }


def build_report() -> dict[str, Any]:
    rows = [*_ag00_rows()]
    rows.extend(_success_row(agent) for agent in ("AG01", "AG02", "AG03", "AG04"))
    rows.extend(_missing_input_rows())
    rows.extend(_controlled_timeout_row(agent) for agent in ("ag01", "ag02", "ag03", "ag04"))
    rows.sort(key=lambda row: (row["agent"], row["category"]))
    success_gaps = [
        row["agent"]
        for row in rows
        if row["category"] == "success" and not row["passed"]
    ]
    return {
        "scope": "R5.8 fifteen-case success, missing-input, and failure-degradation matrix",
        "contains_secrets_or_raw_business_content": False,
        "case_count": len(rows),
        "all_passed": not success_gaps and all(row["passed"] for row in rows),
        "success_gaps": success_gaps,
        "rag_comparison": _rag_comparison_summary(),
        "cases": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = build_report()
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
