"""Offline MockTransport contract tests for the Xingchen AG01 adapter only."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.adapters.xingchen.ag01_client import XingchenAg01Client, XingchenAg01Config
from app.schemas.agent import AgentRequest


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load_mock_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def mock_config(**changes: str | None) -> XingchenAg01Config:
    values: dict[str, str | None] = {
        "api_base": "https://mock.invalid/workflow/v1/chat/completions",
        "api_key": "mock-runtime-value",
        "api_secret": "mock-runtime-value",
        "flow_id": "mock-flow-id",
    }
    values.update(changes)
    return XingchenAg01Config(**values)


def agent_request() -> AgentRequest:
    return AgentRequest(
        schema_version="1.0.0",
        request_id="REQ-MOCK-0001",
        trace_id="TRC-MOCK-0001",
        project_id="PRJ-MOCK-0001",
        base_project_version=3,
        session_id="SESSION-MOCK-0001",
        task_type="research_insight",
        user_query="脱敏离线请求",
        input_files=[],
        context_snapshot={
            "project_id": "PRJ-MOCK-0001",
            "project_version": 3,
            "project_stage": "research_positioning",
        },
        payload={"research_topic": "脱敏主题"},
        requested_output={
            "language": "zh-CN",
            "formats": ["structured_json", "summary_text"],
            "citation_required": True,
        },
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=datetime(2026, 7, 11, 10, 0, tzinfo=timezone.utc),
    )


def mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def assert_error(result, call_state: str, error_code: str) -> None:
    assert result.call_state.value == call_state
    assert result.agent_response is None
    assert result.response_json is None
    assert len(result.errors) == 1
    assert result.errors[0].error_code.value == error_code


def test_request_mapping_and_successful_mock_contract_response() -> None:
    captured: dict[str, Any] = {}
    outer_response = load_mock_fixture("xingchen_ag01_mock_success.json")

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        captured["content_type"] = request.headers["content-type"]
        captured["accept"] = request.headers["accept"]
        return httpx.Response(200, json=outer_response)

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert result.call_state.value == "success"
    assert result.agent_response is not None
    assert result.response_json is not None
    assert result.errors == []
    assert result.agent_response.request_id == "REQ-MOCK-0001"
    assert result.agent_response.agent_id == "AG01_ResearchInsight"
    assert captured["method"] == "POST"
    assert captured["path"] == "/workflow/v1/chat/completions"
    assert captured["content_type"] == "application/json"
    assert captured["accept"] == "text/event-stream"
    assert set(captured["body"]) == {"flow_id", "uid", "parameters", "ext", "stream"}
    assert captured["body"]["uid"] == "SESSION-MOCK-0001"
    assert captured["body"]["stream"] is False
    assert captured["body"]["ext"] == {"bot_id": "AG00_Zhiyan_Main", "caller": "workflow"}
    assert set(captured["body"]["parameters"]) == {"request_json", "AGENT_USER_INPUT"}
    sent_request = AgentRequest.model_validate_json(captured["body"]["parameters"]["request_json"])
    assert sent_request.model_dump(mode="json") == agent_request().model_dump(mode="json")
    assert captured["body"]["parameters"]["AGENT_USER_INPUT"] == agent_request().user_query


def test_response_correlation_mismatch_maps_to_e102() -> None:
    outer_response = load_mock_fixture("xingchen_ag01_mock_success.json")
    outer_response["choices"][0]["delta"]["content"]["trace_id"] = "TRC-MOCK-DIFFERENT"
    with mock_client(lambda request: httpx.Response(200, json=outer_response)) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E102_SCHEMA_VALIDATION_FAILED")


def test_http_200_workflow_business_error_maps_to_e302() -> None:
    outer_response = load_mock_fixture("xingchen_ag01_mock_business_error.json")
    with mock_client(lambda request: httpx.Response(200, json=outer_response)) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E302_SUBFLOW_FAILED")


@pytest.mark.parametrize("status_code", [401, 500])
def test_non_2xx_http_statuses_map_to_e302(status_code: int) -> None:
    with mock_client(lambda request: httpx.Response(status_code, json={"code": 0})) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E302_SUBFLOW_FAILED")


def test_timeout_maps_to_e301() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("mock timeout", request=request)

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E301_WORKFLOW_TIMEOUT")


@pytest.mark.parametrize(
    "response_factory",
    [
        lambda: httpx.Response(200, content=b"{not-json"),
        lambda: httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_missing_output.json")),
        lambda: httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_invalid_inner.json")),
    ],
)
def test_invalid_outer_or_inner_response_contract_maps_to_e102(response_factory) -> None:
    with mock_client(lambda request: response_factory()) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E102_SCHEMA_VALIDATION_FAILED")


def test_missing_runtime_configuration_blocks_without_sending_mock_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_success.json"))

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(flow_id=None), client).invoke(agent_request())

    assert calls == 0
    assert_error(result, "blocked", "E300_AGENT_UNAVAILABLE")
