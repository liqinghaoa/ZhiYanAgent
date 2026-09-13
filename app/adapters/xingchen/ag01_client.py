"""Injectable Xingchen AG01 HTTP adapter with no Settings loading, logging, or retries."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from enum import Enum
from threading import Event, Timer
from typing import Any, Callable

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode, TaskType


AG01_AGENT_ID = "AG01_ResearchInsight"
AG01_TASK_TYPE = TaskType.RESEARCH_INSIGHT
_INVALID_SSE_FRAME = object()


@dataclass(frozen=True, repr=False)
class XingchenAg01Config:
    """Explicit runtime configuration supplied by an upper layer; values are never exposed."""

    api_base: str | None
    api_key: str | None
    api_secret: str | None
    flow_id: str | None
    expected_agent_id: str = AG01_AGENT_ID
    expected_task_type: TaskType = AG01_TASK_TYPE
    workflow_uid: str | None = None
    bot_id: str = "AG00_Zhiyan_Main"
    use_async_workflow_api: bool = False
    use_streaming_workflow_api: bool = False
    async_max_polls: int = 360
    async_poll_interval_seconds: float = 1.0
    total_timeout_seconds: float | None = None

    def is_complete(self) -> bool:
        """Check only whether all runtime values are non-blank without returning them."""
        return all(_has_text(value) for value in (self.api_base, self.api_key, self.api_secret, self.flow_id))


class XingchenCallState(str, Enum):
    """Internal adapter result state, distinct from a public AgentResponse status."""

    SUCCESS = "success"
    BLOCKED = "blocked"
    FAILED = "failed"


class XingchenFailureCategory(str, Enum):
    """Internal, non-sensitive failure sources exposed to the controlled Gate."""

    TIMEOUT = "timeout"
    TRANSPORT_ERROR = "transport_error"
    HTTP_NON_2XX = "http_non_2xx"
    WORKFLOW_BUSINESS_FAILURE = "workflow_business_failure"
    OUTER_JSON_INVALID = "outer_json_invalid"
    AGENT_RESPONSE_MISSING = "agent_response_missing"
    AGENT_RESPONSE_INVALID = "agent_response_invalid"
    RESPONSE_CORRELATION_MISMATCH = "response_correlation_mismatch"


class XingchenAg01CallResult(BaseModel):
    """Safe adapter result with no raw external envelope or runtime configuration."""

    model_config = ConfigDict(extra="forbid")

    call_state: XingchenCallState
    agent_response: AgentResponse | None
    response_json: str | None
    failure_category: XingchenFailureCategory | None = None
    correlation_checks: dict[str, bool] | None = None
    http_status: int | None = Field(default=None, ge=100, le=599)
    errors: list[ErrorItem] = Field(default_factory=list)


class XingchenAg01Client:
    """Invoke a workflow once and strictly validate its final nested AG01 response."""

    def __init__(
        self,
        config: XingchenAg01Config,
        http_client: httpx.Client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        timer_factory: Callable[[float, Callable[[], None]], Timer] = Timer,
    ) -> None:
        self._config = config
        self._http_client = http_client
        self._sleep = sleep
        self._monotonic = monotonic
        self._timer_factory = timer_factory
        # F1：流式过程文本的转发槽。默认 None（同步路径零影响）；流式端点在执行前
        # 通过 set_stream_sink 注入回调，_invoke_streaming 每解码一帧即推送一次增量。
        self._stream_sink: Callable[[str], None] | None = None

    def set_stream_sink(self, sink: Callable[[str], None] | None) -> None:
        """Attach (or detach with None) a callback that receives process text deltas."""
        self._stream_sink = sink

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Perform one workflow execution; async result polling never re-submits it."""
        if not isinstance(agent_request, AgentRequest):
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                None,
                "The AG01 request failed schema validation.",
                recoverable=False,
                suggested_action="Provide a valid public AgentRequest.",
            )
        if not self._config.is_complete():
            return _failure(
                XingchenCallState.BLOCKED,
                ErrorCode.AGENT_UNAVAILABLE,
                None,
                "AG01 runtime configuration is unavailable.",
                recoverable=True,
                suggested_action="Provide the required AG01 runtime configuration before calling.",
            )

        if self._config.use_async_workflow_api:
            return self._invoke_async(agent_request)
        if self._config.use_streaming_workflow_api:
            return self._invoke_streaming(agent_request)
        return self._invoke_sync(agent_request)

    def _invoke_sync(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Perform the legacy single-response request without retries."""

        request_json = agent_request.model_dump_json()
        body = {
            "flow_id": self._config.flow_id,
            "uid": self._config.workflow_uid or agent_request.session_id,
            "parameters": {
                "request_json": request_json,
                "AGENT_USER_INPUT": agent_request.user_query,
            },
            "ext": {"bot_id": self._config.bot_id, "caller": "workflow"},
            "stream": False,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {self._config.api_key}:{self._config.api_secret}",
        }
        try:
            response = self._http_client.post(self._config.api_base, json=body, headers=headers)
        except httpx.TimeoutException:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.WORKFLOW_TIMEOUT,
                XingchenFailureCategory.TIMEOUT,
                "The AG01 workflow call timed out.",
                recoverable=True,
                suggested_action="Retry only after the caller evaluates workflow idempotency.",
            )
        except httpx.RequestError:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.TRANSPORT_ERROR,
                "The AG01 workflow transport failed.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
            )

        if not 200 <= response.status_code < 300:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.HTTP_NON_2XX,
                "The AG01 workflow returned a non-success HTTP status.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
                http_status=response.status_code,
            )
        return self._validated_result(agent_request, response)

    def _invoke_async(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Create one asynchronous execution then query that same execution to a terminal state."""
        submit_url = _async_api_url(self._config.api_base, "chat/completions")
        result_url = _async_api_url(self._config.api_base, "chat/result")
        if submit_url is None or result_url is None:
            return _failure(
                XingchenCallState.BLOCKED,
                ErrorCode.AGENT_UNAVAILABLE,
                None,
                "AG01 asynchronous workflow configuration is unavailable.",
                recoverable=True,
                suggested_action="Configure a supported Xingchen workflow API base before calling.",
            )

        body = {
            "flow_id": self._config.flow_id,
            "uid": self._config.workflow_uid or agent_request.session_id,
            "parameters": {
                "request_json": agent_request.model_dump_json(),
                "AGENT_USER_INPUT": agent_request.user_query,
            },
            "ext": {"bot_id": self._config.bot_id, "caller": "workflow"},
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self._config.api_key}:{self._config.api_secret}",
        }
        submit_response = self._post(submit_url, body, headers)
        if isinstance(submit_response, XingchenAg01CallResult):
            return submit_response
        submit_outer_response = _decode_outer_response(submit_response)
        if submit_outer_response is None:
            return _schema_failure(
                XingchenFailureCategory.OUTER_JSON_INVALID,
                http_status=submit_response.status_code,
            )
        if _workflow_business_failed(submit_outer_response):
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
                "The AG01 asynchronous workflow reported a business failure.",
                recoverable=True,
                suggested_action="Check the workflow result before trying again.",
                http_status=submit_response.status_code,
            )
        execute_id = _async_execute_id(submit_outer_response)
        if execute_id is None:
            return _schema_failure(
                XingchenFailureCategory.OUTER_JSON_INVALID,
                http_status=submit_response.status_code,
            )

        for poll_index in range(max(1, self._config.async_max_polls)):
            result_response = self._post(result_url, {"execute_id": execute_id}, headers)
            if isinstance(result_response, XingchenAg01CallResult):
                return result_response
            result_outer_response = _decode_outer_response(result_response)
            if result_outer_response is None:
                return _schema_failure(
                    XingchenFailureCategory.OUTER_JSON_INVALID,
                    http_status=result_response.status_code,
                )
            if _workflow_business_failed(result_outer_response):
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.SUBFLOW_FAILED,
                    XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
                    "The AG01 asynchronous workflow reported a business failure.",
                    recoverable=True,
                    suggested_action="Check the workflow result before trying again.",
                    http_status=result_response.status_code,
                )
            async_status = _async_execution_status(result_outer_response)
            if async_status == "Success":
                return self._validated_result(agent_request, result_response)
            if async_status == "Interrupt":
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.SUBFLOW_FAILED,
                    XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
                    "The AG01 asynchronous workflow was interrupted.",
                    recoverable=True,
                    suggested_action="Resolve the workflow interruption before trying again.",
                    http_status=result_response.status_code,
                )
            if async_status != "Running":
                return _schema_failure(
                    XingchenFailureCategory.OUTER_JSON_INVALID,
                    http_status=result_response.status_code,
                )
            if poll_index + 1 < max(1, self._config.async_max_polls):
                self._sleep(self._config.async_poll_interval_seconds)

        return _failure(
            XingchenCallState.FAILED,
            ErrorCode.WORKFLOW_TIMEOUT,
            XingchenFailureCategory.TIMEOUT,
            "The AG01 asynchronous workflow did not reach a terminal state in time.",
            recoverable=True,
            suggested_action="Evaluate the workflow duration before starting another execution.",
        )

    def _invoke_streaming(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Consume one documented SSE execution without retaining process frames."""
        deadline = (
            self._monotonic() + self._config.total_timeout_seconds
            if self._config.total_timeout_seconds is not None
            else None
        )
        timed_out = Event()

        def stop_stream_at_deadline() -> None:
            """Interrupt an idle SSE read when no subsequent frame can trigger a deadline check."""
            timed_out.set()
            self._http_client.close()

        watchdog: Timer | None = None
        if self._config.total_timeout_seconds is not None:
            watchdog = self._timer_factory(
                self._config.total_timeout_seconds,
                stop_stream_at_deadline,
            )
            watchdog.daemon = True
            watchdog.start()
        body = {
            "flow_id": self._config.flow_id,
            "uid": self._config.workflow_uid or agent_request.session_id,
            "parameters": {
                "request_json": agent_request.model_dump_json(),
                "AGENT_USER_INPUT": agent_request.user_query,
            },
            "ext": {"bot_id": self._config.bot_id, "caller": "workflow"},
            "stream": True,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {self._config.api_key}:{self._config.api_secret}",
        }
        captured_response: AgentResponse | None = None
        saw_invalid_public_response = False
        try:
            if timed_out.is_set():
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.WORKFLOW_TIMEOUT,
                    XingchenFailureCategory.TIMEOUT,
                    "The AG01 streaming workflow exceeded its total execution time.",
                    recoverable=True,
                    suggested_action="Evaluate workflow duration before starting another execution.",
                )
            with self._http_client.stream(
                "POST",
                self._config.api_base,
                json=body,
                headers=headers,
            ) as response:
                if not 200 <= response.status_code < 300:
                    return _failure(
                        XingchenCallState.FAILED,
                        ErrorCode.SUBFLOW_FAILED,
                        XingchenFailureCategory.HTTP_NON_2XX,
                        "The AG01 workflow returned a non-success HTTP status.",
                        recoverable=True,
                        suggested_action="Check workflow availability before trying again.",
                        http_status=response.status_code,
                    )
                content_type = str(response.headers.get("content-type") or "")
                if "text/event-stream" not in content_type:
                    # F1 优雅回退：未开启 streamOutput 的工作流对 stream=True 请求返回
                    # 完整 JSON 信封而非事件流。此时一次性解析（等价于"等完整响应再
                    # 展示"），不视为错误，也不产生增量帧。
                    outer_response = _decode_outer_response(response)
                    captured_response = None
                    if isinstance(outer_response, dict):
                        candidate_json = _find_agent_response_json(outer_response)
                        if candidate_json is not None:
                            try:
                                captured_response = AgentResponse.model_validate_json(candidate_json)
                            except ValueError:
                                captured_response = None
                    if captured_response is not None:
                        return self._validated_agent_response(
                            agent_request,
                            captured_response,
                            http_status=response.status_code,
                        )
                    return _schema_failure(
                        XingchenFailureCategory.AGENT_RESPONSE_MISSING,
                        http_status=response.status_code,
                    )
                for line in response.iter_lines():
                    if timed_out.is_set() or (deadline is not None and self._monotonic() >= deadline):
                        return _failure(
                            XingchenCallState.FAILED,
                            ErrorCode.WORKFLOW_TIMEOUT,
                            XingchenFailureCategory.TIMEOUT,
                            "The AG01 streaming workflow exceeded its total execution time.",
                            recoverable=True,
                            suggested_action="Evaluate workflow duration before starting another execution.",
                            http_status=response.status_code,
                        )
                    outer_response = _decode_sse_frame(line)
                    if outer_response is None:
                        continue
                    if self._stream_sink is not None:
                        delta = _extract_text_delta(outer_response)
                        if delta:
                            try:
                                self._stream_sink(delta)
                            except Exception:
                                # 转发失败绝不影响执行与终态落库。
                                self._stream_sink = None
                    if outer_response is _INVALID_SSE_FRAME:
                        return _schema_failure(
                            XingchenFailureCategory.OUTER_JSON_INVALID,
                            http_status=response.status_code,
                        )
                    if _workflow_business_failed(outer_response):
                        return _failure(
                            XingchenCallState.FAILED,
                            ErrorCode.SUBFLOW_FAILED,
                            XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
                            "The AG01 workflow reported a business failure.",
                            recoverable=True,
                            suggested_action="Check the workflow result before trying again.",
                            http_status=response.status_code,
                        )
                    candidate_json = _find_agent_response_json(outer_response)
                    if candidate_json is not None:
                        try:
                            captured_response = AgentResponse.model_validate_json(candidate_json)
                        except ValueError:
                            saw_invalid_public_response = True
                    if _stream_finish_reason(outer_response) == "stop":
                        if captured_response is not None:
                            return self._validated_agent_response(
                                agent_request,
                                captured_response,
                                http_status=response.status_code,
                            )
                        return _schema_failure(
                            (
                                XingchenFailureCategory.AGENT_RESPONSE_INVALID
                                if saw_invalid_public_response
                                else XingchenFailureCategory.AGENT_RESPONSE_MISSING
                            ),
                            http_status=response.status_code,
                        )
        except httpx.TimeoutException:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.WORKFLOW_TIMEOUT,
                XingchenFailureCategory.TIMEOUT,
                "The AG01 streaming workflow call timed out.",
                recoverable=True,
                suggested_action="Evaluate workflow duration before starting another execution.",
            )
        except httpx.RequestError:
            if timed_out.is_set():
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.WORKFLOW_TIMEOUT,
                    XingchenFailureCategory.TIMEOUT,
                    "The AG01 streaming workflow exceeded its total execution time.",
                    recoverable=True,
                    suggested_action="Evaluate workflow duration before starting another execution.",
                )
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.TRANSPORT_ERROR,
                "The AG01 workflow transport failed.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
            )
        except RuntimeError:
            if timed_out.is_set():
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.WORKFLOW_TIMEOUT,
                    XingchenFailureCategory.TIMEOUT,
                    "The AG01 streaming workflow exceeded its total execution time.",
                    recoverable=True,
                    suggested_action="Evaluate workflow duration before starting another execution.",
                )
            raise
        except Exception:
            # Closing the httpx client from the watchdog can surface a provider
            # or stream implementation exception other than RequestError or
            # RuntimeError. Once the deadline flag is set, the public outcome
            # is still a timeout and must not degrade into execution_error.
            if timed_out.is_set():
                return _failure(
                    XingchenCallState.FAILED,
                    ErrorCode.WORKFLOW_TIMEOUT,
                    XingchenFailureCategory.TIMEOUT,
                    "The AG01 streaming workflow exceeded its total execution time.",
                    recoverable=True,
                    suggested_action="Evaluate workflow duration before starting another execution.",
                )
            raise
        finally:
            if watchdog is not None:
                watchdog.cancel()
        return _schema_failure(XingchenFailureCategory.AGENT_RESPONSE_MISSING)

    def _post(
        self,
        url: str,
        body: dict[str, Any],
        headers: dict[str, str],
    ) -> httpx.Response | XingchenAg01CallResult:
        """Send one protocol request and reduce transport failures without retaining envelope data."""
        try:
            response = self._http_client.post(url, json=body, headers=headers)
        except httpx.TimeoutException:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.WORKFLOW_TIMEOUT,
                XingchenFailureCategory.TIMEOUT,
                "The AG01 workflow call timed out.",
                recoverable=True,
                suggested_action="Evaluate workflow duration before starting another execution.",
            )
        except httpx.RequestError:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.TRANSPORT_ERROR,
                "The AG01 workflow transport failed.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
            )
        if not 200 <= response.status_code < 300:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.HTTP_NON_2XX,
                "The AG01 workflow returned a non-success HTTP status.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
                http_status=response.status_code,
            )
        return response

    def _validated_result(
        self,
        agent_request: AgentRequest,
        response: httpx.Response,
    ) -> XingchenAg01CallResult:
        """Validate a terminal outer envelope without exposing its content."""
        try:
            outer_response = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return _schema_failure(
                XingchenFailureCategory.OUTER_JSON_INVALID,
                http_status=response.status_code,
            )
        return self._validated_outer_result(
            agent_request,
            outer_response,
            http_status=response.status_code,
        )

    def _validated_outer_result(
        self,
        agent_request: AgentRequest,
        outer_response: Any,
        *,
        http_status: int,
    ) -> XingchenAg01CallResult:
        """Validate one terminal outer envelope without retaining it."""
        if _workflow_business_failed(outer_response):
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                XingchenFailureCategory.WORKFLOW_BUSINESS_FAILURE,
                "The AG01 workflow reported a business failure.",
                recoverable=True,
                suggested_action="Check the workflow result before trying again.",
                http_status=http_status,
            )

        response_json = _find_agent_response_json(outer_response)
        if response_json is None:
            return _schema_failure(
                XingchenFailureCategory.AGENT_RESPONSE_MISSING,
                http_status=http_status,
            )
        try:
            agent_response = AgentResponse.model_validate_json(response_json)
        except ValueError:
            return _schema_failure(
                XingchenFailureCategory.AGENT_RESPONSE_INVALID,
                http_status=http_status,
            )
        return self._validated_agent_response(
            agent_request,
            agent_response,
            http_status=http_status,
        )

    def _validated_agent_response(
        self,
        agent_request: AgentRequest,
        agent_response: AgentResponse,
        *,
        http_status: int,
    ) -> XingchenAg01CallResult:
        """Validate a public response that was safely extracted from an outer envelope."""
        correlation_checks = _response_correlation_checks(
            agent_request,
            agent_response,
            expected_agent_id=self._config.expected_agent_id,
            expected_task_type=self._config.expected_task_type,
        )
        if not all(correlation_checks.values()):
            return _schema_failure(
                XingchenFailureCategory.RESPONSE_CORRELATION_MISMATCH,
                http_status=http_status,
                correlation_checks=correlation_checks,
            )

        return XingchenAg01CallResult(
            call_state=XingchenCallState.SUCCESS,
            agent_response=agent_response,
            response_json=agent_response.model_dump_json(),
            failure_category=None,
            http_status=http_status,
            errors=[],
        )


def _workflow_business_failed(outer_response: Any) -> bool:
    """Match the Gate's nonzero business-code and node-error envelope checks without exposing it."""
    if not isinstance(outer_response, dict):
        return False
    if isinstance(outer_response.get("code"), int) and outer_response["code"] != 0:
        return True
    workflow_step = outer_response.get("workflow_step")
    node = workflow_step.get("node") if isinstance(workflow_step, dict) else None
    error_outputs = node.get("error_outputs") if isinstance(node, dict) else None
    return isinstance(error_outputs, dict) and bool(error_outputs)


def _async_api_url(api_base: str | None, operation: str) -> str | None:
    """Derive a documented asynchronous endpoint without exposing configured URLs."""
    if not _has_text(api_base):
        return None
    sync_suffix = "/workflow/v1/chat/completions"
    async_suffix = f"/workflow/v1/async/{operation}"
    if not api_base.endswith(sync_suffix):
        return None
    return f"{api_base[:-len(sync_suffix)]}{async_suffix}"


def _decode_sse_frame(line: str) -> Any | None:
    """Decode one SSE data line and discard blank, comment, control, and done frames."""
    frame = line.strip()
    if not frame or frame == "[DONE]" or frame.startswith((":", "event:", "id:", "retry:")):
        return None
    if frame.startswith("data:"):
        frame = frame.removeprefix("data:").strip()
        if not frame or frame == "[DONE]":
            return None
    try:
        return json.loads(frame)
    except json.JSONDecodeError:
        return _INVALID_SSE_FRAME


def _stream_finish_reason(outer_response: Any) -> str | None:
    """Read only the terminal marker needed to decide whether a frame is final."""
    if not isinstance(outer_response, dict):
        return None
    choices = outer_response.get("choices")
    if not isinstance(choices, list):
        return None
    for choice in choices:
        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
        if isinstance(finish_reason, str):
            return finish_reason
    return None


def _extract_text_delta(outer_response: Any) -> str:
    """F1：Extract the incremental process text of one SSE frame (OpenAI-style choices)."""
    if not isinstance(outer_response, dict):
        return ""
    choices = outer_response.get("choices")
    if not isinstance(choices, list):
        return ""
    parts: list[str] = []
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        delta = choice.get("delta")
        if isinstance(delta, dict):
            text = delta.get("content")
            if isinstance(text, str) and text:
                parts.append(text)
    return "".join(parts)


def _decode_outer_response(response: httpx.Response) -> Any | None:
    """Decode an outer envelope only long enough to validate the current operation."""
    try:
        return response.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return None


def _async_execute_id(outer_response: Any) -> str | None:
    """Read only the opaque execution handle needed for in-memory result polling."""
    if not isinstance(outer_response, dict):
        return None
    data = outer_response.get("data")
    execute_id = data.get("execute_id") if isinstance(data, dict) else None
    return execute_id if isinstance(execute_id, str) and execute_id.strip() else None


def _async_execution_status(outer_response: Any) -> str | None:
    """Return only a documented async terminal-state label; never retain the envelope."""
    if not isinstance(outer_response, dict):
        return None
    data = outer_response.get("data")
    status = data.get("status") if isinstance(data, dict) else None
    return status if isinstance(status, str) else None


def _find_agent_response_json(value: Any, depth: int = 0) -> str | None:
    """Recursively locate the Gate-style nested response object or JSON string without retaining it."""
    if depth > 8:
        return None
    if isinstance(value, dict):
        if {"response_id", "request_id", "agent_id", "status"}.issubset(value):
            return json.dumps(value, ensure_ascii=False)
        for child in value.values():
            found = _find_agent_response_json(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_agent_response_json(child, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, str):
        candidate = value.strip()
        fence = chr(96) * 3
        if candidate.startswith(fence):
            candidate = re.sub(
                r"^" + re.escape(fence) + r"(?:json)?\s*|\s*" + re.escape(fence) + r"$",
                "",
                candidate,
                flags=re.IGNORECASE,
            ).strip()
        try:
            decoded, _ = json.JSONDecoder().raw_decode(candidate)
        except json.JSONDecodeError:
            return None
        return _find_agent_response_json(decoded, depth + 1)
    return None


def _response_matches_request(
    agent_request: AgentRequest,
    agent_response: AgentResponse,
    *,
    expected_agent_id: str = AG01_AGENT_ID,
    expected_task_type: TaskType = AG01_TASK_TYPE,
) -> bool:
    """Require public association fields and the injected Agent identity to match exactly."""
    return all(_response_correlation_checks(agent_request, agent_response, expected_agent_id=expected_agent_id, expected_task_type=expected_task_type).values())


def _response_correlation_checks(
    agent_request: AgentRequest,
    agent_response: AgentResponse,
    *,
    expected_agent_id: str = AG01_AGENT_ID,
    expected_task_type: TaskType = AG01_TASK_TYPE,
) -> dict[str, bool]:
    """Expose only boolean association checks; never expose identifiers or response content."""
    return {
        "schema_version": agent_response.schema_version == "1.0.0",
        "request_id": agent_response.request_id == agent_request.request_id,
        "trace_id": agent_response.trace_id == agent_request.trace_id,
        "project_id": agent_response.project_id == agent_request.project_id,
        "base_project_version": agent_response.base_project_version == agent_request.base_project_version,
        "agent_id": agent_response.agent_id == expected_agent_id,
        "task_type": agent_response.task_type is expected_task_type,
    }


def _schema_failure(
    category: XingchenFailureCategory,
    *,
    http_status: int | None = None,
    correlation_checks: dict[str, bool] | None = None,
) -> XingchenAg01CallResult:
    """Return a sanitized public validation error without echoing external response values."""
    return _failure(
        XingchenCallState.FAILED,
        ErrorCode.SCHEMA_VALIDATION_FAILED,
        category,
        "The AG01 workflow response failed schema validation.",
        recoverable=True,
        suggested_action="Resolve the AG01 workflow response contract.",
        http_status=http_status,
        correlation_checks=correlation_checks,
    )


def _failure(
    call_state: XingchenCallState,
    error_code: ErrorCode,
    failure_category: XingchenFailureCategory | None,
    message: str,
    *,
    recoverable: bool,
    suggested_action: str,
    http_status: int | None = None,
    correlation_checks: dict[str, bool] | None = None,
) -> XingchenAg01CallResult:
    """Build a safe public error item without endpoint, credential, flow, or raw-response data."""
    return XingchenAg01CallResult(
        call_state=call_state,
        agent_response=None,
        response_json=None,
        failure_category=failure_category,
        http_status=http_status,
        correlation_checks=correlation_checks,
        errors=[
            ErrorItem(
                error_code=error_code,
                message=message,
                field=None,
                recoverable=recoverable,
                suggested_action=suggested_action,
            )
        ],
    )


def _has_text(value: str | None) -> bool:
    """Treat absent and whitespace-only injected runtime values as unavailable."""
    return value is not None and bool(value.strip())
