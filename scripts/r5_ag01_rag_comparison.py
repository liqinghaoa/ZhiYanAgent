"""Run the bounded 3x2 AG01 RAG comparison.

The comparison keeps the request contract and model settings fixed while
switching only the published Flow ID between the dual-KB flow and the no-KB03
baseline.  It emits redacted metrics only; raw prompts and model content are
not written to the record.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RECORD_ROOT = ROOT.parent / "tiaozhanbei_research" / "record"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.adapters.xingchen.ag01_client import XingchenAg01Client, XingchenAg01Config  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.ids import generate_project_id  # noqa: E402
from app.schemas.common import AgentCaller  # noqa: E402
from app.services.demo_agents import build_demo_agent_request, get_demo_agent_spec  # noqa: E402
from scripts.ag01_real_integration import build_context_snapshot, build_project_context  # noqa: E402


FIXED_CASES = [
    {
        "case_id": "Q1",
        "research_topic": "医学图像分割中 CNN-Transformer 混合模型",
        "question": "CNN-Transformer 混合模型相对纯 CNN 基线的性能优势与局限是什么？",
    },
    {
        "case_id": "Q2",
        "research_topic": "小样本医学图像分割的混合模型泛化",
        "question": "小样本医学图像分割中，混合模型的泛化与数据效率有哪些研究证据和空白？",
    },
    {
        "case_id": "Q3",
        "research_topic": "医学图像分割的边界与全局上下文建模",
        "question": "边界建模与全局上下文建模如何影响医学图像分割中的模型选择？",
    },
]


def build_request(case: dict, suffix: str):
    spec = get_demo_agent_spec("ag01")
    assert spec is not None
    project_id = generate_project_id()
    request = build_demo_agent_request(
        spec,
        build_project_context(project_id),
        build_context_snapshot(project_id),
        session_id=f"r5-rag-{case['case_id'].lower()}-{suffix}",
    )
    payload = dict(request.payload)
    payload.update(
        {
            "user_input": case["question"],
            "research_topic": case["research_topic"],
            "focus_questions": [case["question"]],
            "requested_tasks": [
                "literature_evidence",
                "method_comparison",
                "research_gap",
                "candidate_innovations",
            ],
        }
    )
    return request.model_copy(
        update={
            "user_query": case["question"],
            "payload": payload,
            "caller": AgentCaller(agent_id="AG00_Zhiyan_Main", agent_version="0.2.0-dev"),
        }
    )


def summarize(call, case: dict, variant: str, elapsed: float) -> dict:
    response = call.agent_response
    evidence = response.evidence if response else []
    located = [
        item for item in evidence
        if (item.file_id and item.page) or (item.title and item.section)
    ]
    return {
        "case_id": case["case_id"],
        "variant": variant,
        "provider_called": True,
        "streaming": True,
        "call_state": call.call_state.value,
        "http_status": call.http_status,
        "contract_valid": bool(response is not None and all((call.correlation_checks or {}).values())),
        "response_status": response.status.value if response else None,
        "artifact_count": len(response.artifacts) if response else 0,
        "evidence_count": len(evidence),
        "located_evidence_count": len(located),
        "located_evidence_ratio": round(len(located) / len(evidence), 3) if evidence else 0.0,
        "warning_count": len(response.warnings) if response else 0,
        "error_count": len(response.errors) if response else len(call.errors),
        "elapsed_seconds": round(elapsed, 2),
        "unsupported_claims_count": None,
        "human_completeness_score": None,
        "passed": bool(
            call.call_state.value == "success"
            and response is not None
            and response.status.value in {"success", "partial_success"}
            and response.artifacts
        ),
    }


def run_variant(flow_id: str, variant: str, case: dict) -> dict:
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
                flow_id=flow_id,
                expected_agent_id=spec.agent_id,
                expected_task_type=spec.task_type,
                bot_id=spec.bot_id,
                use_streaming_workflow_api=True,
                total_timeout_seconds=settings.ag01_execution_timeout_seconds,
            ),
            transport,
        )
        call = client.invoke(build_request(case, variant))
    return summarize(call, case, variant, time.monotonic() - started)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--enabled-flow-id", required=True)
    parser.add_argument("--disabled-flow-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for case in FIXED_CASES:
        rows.append(run_variant(args.enabled_flow_id, "kb03_enabled", case))
        rows.append(run_variant(args.disabled_flow_id, "kb03_disabled", case))
    report = {
        "scope": "R5.9 AG01 minimal 3x2 RAG comparison",
        "contains_secrets_or_raw_business_content": False,
        "same_contract": True,
        "model": "Spark 4.0 Ultra",
        "case_count": len(FIXED_CASES),
        "call_count": len(rows),
        "manual_metrics_pending": ["unsupported_claims_count", "human_completeness_score"],
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
