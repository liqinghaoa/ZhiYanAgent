"""Run the two approved AG03 acceptance cases through the local API only.

The service, rather than this runner, owns the Xingchen invocation.  Output is
intentionally reduced to public response fields so it can be archived safely.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx


URL = "http://127.0.0.1:8000/api/projects/standalone-agent-runs/ag03"
OUTPUT = Path(__file__).with_name("local-ag03-acceptance-results.json")

VALUES = [
    0.78, 0.81, 0.80, 0.79, 0.83, 0.77, 0.82, 0.80,
    0.84, 0.86, 0.85, 0.87, 0.88, 0.86, 0.89, 0.87,
]


def structured_results() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, value in enumerate(VALUES, start=1):
        rows.append(
            {
                "experiment_id": "EXP-20260907-AG03-001",
                "metric_name": "Dice",
                "value": value,
                "case_id": f"Case-{index:02d}",
            }
        )
    return rows


def body(case: str) -> dict[str, object]:
    common: dict[str, object] = {
        "session_id": f"local-ag03-{case}-acceptance-001",
        "structured_results": structured_results(),
        "save_to_project": False,
        "target_project_id": None,
        "requested_language": "zh-CN",
    }
    if case == "descriptive":
        return {
            **common,
            "user_query": "请对该实验结果进行描述性汇总，说明两组 Dice 的样本量、均值、中位数与极值，并指出是否存在数据不足。",
            "analysis_mode": "descriptive",
            "hypothesis": None,
            "experiment_description": None,
        }
    return {
        **common,
        "user_query": "请检验增强方法是否比基线方法具有更高的 Dice，并说明使用的比较方法、结果与结论边界。",
        "analysis_mode": "hypothesis_validation",
        "hypothesis": "The enhanced method has higher Dice than the baseline on the same test set.",
        "experiment_description": "Compare baseline and enhanced on the same deidentified test cases with the same evaluation protocol.",
    }


def compact_payload(payload: object) -> object:
    if not isinstance(payload, dict):
        return {"payload_type": type(payload).__name__}
    response = payload.get("agent_response")
    errors = payload.get("errors")
    return {
        "call_state": payload.get("call_state"),
        "response_status": response.get("status") if isinstance(response, dict) else None,
        "response_agent_id": response.get("agent_id") if isinstance(response, dict) else None,
        "artifact_types": [item.get("artifact_type") for item in response.get("artifacts", [])]
        if isinstance(response, dict) and isinstance(response.get("artifacts"), list)
        else [],
        "error_codes": [item.get("code") for item in errors]
        if isinstance(errors, list)
        else [],
        "error_messages": [item.get("message") for item in errors]
        if isinstance(errors, list)
        else [],
    }


def main() -> None:
    report: list[dict[str, object]] = []
    cases = tuple(sys.argv[1:]) or ("descriptive", "hypothesis")
    if any(case not in {"descriptive", "hypothesis"} for case in cases):
        raise SystemExit("supported cases: descriptive, hypothesis")
    with httpx.Client(
        timeout=httpx.Timeout(connect=15, read=360, write=30, pool=30),
        trust_env=False,
    ) as client:
        for case in cases:
            started = time.monotonic()
            try:
                response = client.post(URL, json=body(case))
                elapsed = round(time.monotonic() - started, 3)
                try:
                    payload: object = response.json()
                except ValueError:
                    payload = None
                report.append(
                    {
                        "case": case,
                        "local_http_status": response.status_code,
                        "elapsed_seconds": elapsed,
                        "result": compact_payload(payload),
                    }
                )
            except Exception as exc:  # result must still make the failed call auditable
                report.append(
                    {
                        "case": case,
                        "local_http_status": None,
                        "elapsed_seconds": round(time.monotonic() - started, 3),
                        "result": {
                            "exception_type": type(exc).__name__,
                            "exception_message": str(exc),
                        },
                    }
                )
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(OUTPUT)


if __name__ == "__main__":
    main()
