"""Offline MockTransport contract tests for the Xingchen AG01 adapter only."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.adapters.xingchen.ag01_client import (
    XingchenAg01Client,
    XingchenAg01Config,
    XingchenFailureCategory,
)
from app.schemas.agent import AgentRequest


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load_mock_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def mock_config(**changes: Any) -> XingchenAg01Config:
    values: dict[str, Any] = {
        "api_base": "https://mock.invalid/workflow/v1/chat/completions",
        "api_key": "mock-runtime-value",
        "api_secret": "mock-runtime-value",
        "flow_id": "mock-flow-id",
        "bot_id": "AG01_ResearchInsight_DEV",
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


def assert_error(
    result,
    call_state: str,
    error_code: str,
    failure_category: XingchenFailureCategory | None,
) -> None:
    assert result.call_state.value == call_state
    assert result.agent_response is None
    assert result.response_json is None
    assert result.failure_category is failure_category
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
    assert result.failure_category is None
    assert result.http_status == 200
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
    assert captured["body"]["ext"] == {"bot_id": "AG01_ResearchInsight_DEV", "caller": "workflow"}
    assert set(captured["body"]["parameters"]) == {"request_json", "AGENT_USER_INPUT"}
    sent_request = AgentRequest.model_validate_json(captured["body"]["parameters"]["request_json"])
    assert sent_request.model_dump(mode="json") == agent_request().model_dump(mode="json")
    assert captured["body"]["parameters"]["AGENT_USER_INPUT"] == agent_request().user_query


def test_async_demo_mode_submits_once_then_polls_same_execution_to_success() -> None:
    paths: list[str] = []
    bodies: list[dict[str, Any]] = []
    sleeps: list[float] = []
    inner_response = load_mock_fixture("xingchen_ag01_mock_success.json")["choices"][0]["delta"]["content"]
    responses = iter(
        [
            {"code": 0, "data": {"execute_id": "mock-execution"}},
            {"code": 0, "data": {"status": "Running"}},
            {
                "code": 0,
                "data": {
                    "status": "Success",
                    "output": {"content": json.dumps(inner_response, ensure_ascii=False)},
                },
            },
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=next(responses))

    with mock_client(handler) as client:
        result = XingchenAg01Client(
            mock_config(
                use_async_workflow_api=True,
                async_max_polls=3,
                async_poll_interval_seconds=0,
            ),
            client,
            sleep=sleeps.append,
        ).invoke(agent_request())

    assert result.call_state.value == "success"
    assert result.agent_response is not None
    assert result.failure_category is None
    assert result.http_status == 200
    assert paths == [
        "/workflow/v1/async/chat/completions",
        "/workflow/v1/async/chat/result",
        "/workflow/v1/async/chat/result",
    ]
    assert set(bodies[0]) == {"flow_id", "uid", "parameters", "ext"}
    assert "stream" not in bodies[0]
    assert bodies[1] == bodies[2] == {"execute_id": "mock-execution"}
    assert sleeps == [0]


def test_async_demo_mode_times_out_without_resubmitting_execution() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"code": 0, "data": {"execute_id": "mock-execution"}})
        return httpx.Response(200, json={"code": 0, "data": {"status": "Running"}})

    with mock_client(handler) as client:
        result = XingchenAg01Client(
            mock_config(
                use_async_workflow_api=True,
                async_max_polls=2,
                async_poll_interval_seconds=0,
            ),
            client,
            sleep=lambda _: None,
        ).invoke(agent_request())

    assert_error(result, "failed", "E301_WORKFLOW_TIMEOUT", XingchenFailureCategory.TIMEOUT)
    assert paths.count("/workflow/v1/async/chat/completions") == 1
    assert paths.count("/workflow/v1/async/chat/result") == 2


def test_streaming_demo_mode_uses_public_response_before_an_empty_stop_frame() -> None:
    captured: dict[str, Any] = {}
    public_response_frame = load_mock_fixture("xingchen_ag01_mock_success.json")
    public_response_frame["choices"][0]["finish_reason"] = None
    process_frame = {
        "code": 0,
        "workflow_step": {"progress": 0.5},
        "choices": [{"delta": {"content": ""}, "finish_reason": "ping"}],
    }
    terminal_frame = {
        "code": 0,
        "workflow_step": {"progress": 1},
        "choices": [{"delta": {"content": ""}, "finish_reason": "stop"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["accept"] = request.headers["accept"]
        content = (
            f"data: {json.dumps(process_frame)}\n\n"
            f"data: {json.dumps(public_response_frame)}\n\n"
            f"data: {json.dumps(terminal_frame)}\n\n"
            "data: [DONE]\n\n"
        ).encode("utf-8")
        return httpx.Response(200, content=content)

    with mock_client(handler) as client:
        result = XingchenAg01Client(
            mock_config(use_streaming_workflow_api=True),
            client,
        ).invoke(agent_request())

    assert result.call_state.value == "success"
    assert result.agent_response is not None
    assert result.failure_category is None
    assert result.http_status == 200
    assert result.response_json is not None
    assert json.loads(result.response_json)["response_id"] == (
        public_response_frame["choices"][0]["delta"]["content"]["response_id"]
    )
    assert captured["accept"] == "text/event-stream"
    assert captured["body"]["stream"] is True


def test_streaming_demo_mode_enforces_total_timeout_while_frames_keep_arriving() -> None:
    process_frames = "".join(
        f"data: {json.dumps({'code': 0, 'workflow_step': {'progress': index / 10}})}\n\n"
        for index in range(3)
    ).encode("utf-8")
    clock_values = iter([100.0, 100.5, 102.0])

    with mock_client(lambda request: httpx.Response(200, content=process_frames)) as client:
        result = XingchenAg01Client(
            mock_config(
                use_streaming_workflow_api=True,
                total_timeout_seconds=1.0,
            ),
            client,
            monotonic=lambda: next(clock_values),
        ).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E301_WORKFLOW_TIMEOUT",
        XingchenFailureCategory.TIMEOUT,
    )
    assert result.http_status == 200


def test_streaming_demo_mode_watchdog_interrupts_before_the_first_sse_frame() -> None:
    class ImmediateTimer:
        daemon = False

        def __init__(self, _seconds, callback) -> None:
            self._callback = callback

        def start(self) -> None:
            self._callback()

        def cancel(self) -> None:
            return None

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"")

    with mock_client(handler) as client:
        result = XingchenAg01Client(
            mock_config(
                use_streaming_workflow_api=True,
                total_timeout_seconds=1.0,
            ),
            client,
            timer_factory=ImmediateTimer,
        ).invoke(agent_request())

    assert calls == 0
    assert client.is_closed is True
    assert_error(
        result,
        "failed",
        "E301_WORKFLOW_TIMEOUT",
        XingchenFailureCategory.TIMEOUT,
    )


def test_streaming_watchdog_maps_non_transport_close_exception_to_timeout() -> None:
    class CloseRaisingClient:
        def __init__(self) -> None:
            self.closed = False

        def stream(self, *_args, **_kwargs):
            raise ValueError("stream closed by watchdog")

        def close(self) -> None:
            self.closed = True

    class ImmediateTimer:
        daemon = False

        def __init__(self, _seconds, callback) -> None:
            self._callback = callback

        def start(self) -> None:
            self._callback()

        def cancel(self) -> None:
            return None

    client = CloseRaisingClient()
    result = XingchenAg01Client(
        mock_config(use_streaming_workflow_api=True, total_timeout_seconds=1.0),
        client,
        timer_factory=ImmediateTimer,
    ).invoke(agent_request())

    assert_error(result, "failed", "E301_WORKFLOW_TIMEOUT", XingchenFailureCategory.TIMEOUT)
    assert client.closed is True


def test_invalid_stream_frame_maps_to_safe_outer_json_category() -> None:
    with mock_client(lambda request: httpx.Response(200, content=b"data: not-json\n\n")) as client:
        result = XingchenAg01Client(
            mock_config(use_streaming_workflow_api=True),
            client,
        ).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E102_SCHEMA_VALIDATION_FAILED",
        XingchenFailureCategory.OUTER_JSON_INVALID,
    )
    assert result.http_status == 200


def test_response_correlation_mismatch_maps_to_e102() -> None:
    outer_response = load_mock_fixture("xingchen_ag01_mock_success.json")
    outer_response["choices"][0]["delta"]["content"]["trace_id"] = "TRC-MOCK-DIFFERENT"
    with mock_client(lambda request: httpx.Response(200, json=outer_response)) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E102_SCHEMA_VALIDATION_FAILED",
        XingchenFailureCategory.RESPONSE_CORRELATION_MISMATCH,
    )
    assert result.correlation_checks == {
        "schema_version": True,
        "request_id": True,
        "trace_id": False,
        "project_id": True,
        "base_project_version": True,
        "agent_id": True,
        "task_type": True,
    }


def test_platform_output_with_trailing_presentation_lines_is_extracted() -> None:
    inner = json.dumps(
        load_mock_fixture("xingchen_ag01_mock_success.json")["choices"][0]["delta"]["content"],
        ensure_ascii=False,
    )
    outer_response = {"output": inner + "\npresentation summary\npartial_success"}
    with mock_client(lambda request: httpx.Response(200, json=outer_response)) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert result.call_state.value == "success"
    assert result.agent_response is not None
    assert result.failure_category is None


def test_http_200_workflow_business_error_maps_to_e302() -> None:
    outer_response = load_mock_fixture("xingchen_ag01_mock_business_error.json")
    with mock_client(lambda request: httpx.Response(200, json=outer_response)) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E302_SUBFLOW_FAILED",
        XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
    )


@pytest.mark.parametrize("status_code", [401, 500])
def test_non_2xx_http_statuses_map_to_e302(status_code: int) -> None:
    with mock_client(lambda request: httpx.Response(status_code, json={"code": 0})) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E302_SUBFLOW_FAILED",
        XingchenFailureCategory.HTTP_NON_2XX,
    )
    assert result.http_status == status_code


def test_timeout_maps_to_e301() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("mock timeout", request=request)

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E301_WORKFLOW_TIMEOUT",
        XingchenFailureCategory.TIMEOUT,
    )


def test_non_timeout_request_error_maps_to_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mock connection error", request=request)

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(
        result,
        "failed",
        "E302_SUBFLOW_FAILED",
        XingchenFailureCategory.TRANSPORT_ERROR,
    )


@pytest.mark.parametrize(
    ("response_factory", "failure_category"),
    [
        (
            lambda: httpx.Response(200, content=b"{not-json"),
            XingchenFailureCategory.OUTER_JSON_INVALID,
        ),
        (
            lambda: httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_missing_output.json")),
            XingchenFailureCategory.AGENT_RESPONSE_MISSING,
        ),
        (
            lambda: httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_invalid_inner.json")),
            XingchenFailureCategory.AGENT_RESPONSE_INVALID,
        ),
    ],
)
def test_invalid_outer_or_inner_response_contract_maps_to_safe_category(
    response_factory,
    failure_category: XingchenFailureCategory,
) -> None:
    with mock_client(lambda request: response_factory()) as client:
        result = XingchenAg01Client(mock_config(), client).invoke(agent_request())

    assert_error(result, "failed", "E102_SCHEMA_VALIDATION_FAILED", failure_category)
    assert result.http_status == 200


def test_missing_runtime_configuration_blocks_without_sending_mock_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=load_mock_fixture("xingchen_ag01_mock_success.json"))

    with mock_client(handler) as client:
        result = XingchenAg01Client(mock_config(flow_id=None), client).invoke(agent_request())

    assert calls == 0
    assert_error(result, "blocked", "E300_AGENT_UNAVAILABLE", None)
