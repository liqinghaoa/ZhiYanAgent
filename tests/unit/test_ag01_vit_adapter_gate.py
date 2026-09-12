"""Offline allow-list tests for the controlled AG01 HTTP Gate summary."""

from __future__ import annotations

import json
from pathlib import Path

import scripts.ag01_vit_adapter_gate as gate
from scripts.ag01_vit_adapter_gate import _safe_summary
from app.adapters.xingchen.ag01_client import (
    XingchenAg01CallResult,
    XingchenCallState,
    XingchenFailureCategory,
)
from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode


def test_failure_summary_contains_only_allow_listed_safe_fields() -> None:
    result = XingchenAg01CallResult(
        call_state=XingchenCallState.FAILED,
        agent_response=None,
        response_json=None,
        failure_category=XingchenFailureCategory.HTTP_NON_2XX,
        http_status=503,
        errors=[
            ErrorItem(
                error_code=ErrorCode.SUBFLOW_FAILED,
                message="safe mock failure",
                field=None,
                recoverable=True,
                suggested_action="safe mock action",
            )
        ],
    )

    summary = _safe_summary(result)

    assert set(summary) == {
        "call_state",
        "contract_valid",
        "transport_and_contract_pass",
        "workflow_output_pass",
        "response_status",
        "failure_code",
        "failure_category",
        "http_status",
        "artifacts_count",
        "memory_updates_count",
        "warnings_count",
        "errors_count",
    }
    assert summary["failure_code"] == "E302_SUBFLOW_FAILED"
    assert summary["failure_category"] == "http_non_2xx"
    assert summary["http_status"] == 503


def test_without_real_flag_never_enters_real_gate(
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(
        gate,
        "run_real_gate",
        lambda: (_ for _ in ()).throw(AssertionError("real gate must not run")),
    )

    assert gate.main([]) == 0

    summary = json.loads(capsys.readouterr().out)
    assert summary["call_state"] == "not_called"
    assert summary["failure_category"] is None


def test_real_gate_uses_process_environment_without_dotenv(
    monkeypatch,
) -> None:
    calls: list[object] = []

    class MissingSettings:
        def ag01_missing_variable_names(self) -> tuple[str, ...]:
            return ("XINGCHEN_API_KEY",)

    def settings_factory(*, _env_file):
        calls.append(_env_file)
        return MissingSettings()

    monkeypatch.setattr(gate, "Settings", settings_factory)
    monkeypatch.setattr(gate, "_persist_summary", lambda summary: Path("safe-summary.db"))
    monkeypatch.setattr(gate, "_emit", lambda summary: None)

    assert gate.run_real_gate() == 2
    assert calls == [None]
