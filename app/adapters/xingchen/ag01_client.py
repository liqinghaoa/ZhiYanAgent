"""Injectable Xingchen AG01 HTTP adapter with no Settings loading, logging, or retries."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode, TaskType


AG01_AGENT_ID = "AG01_ResearchInsight"
AG01_TASK_TYPE = TaskType.RESEARCH_INSIGHT


@dataclass(frozen=True, repr=False)
class XingchenAg01Config:
    """Explicit runtime configuration supplied by an upper layer; values are never exposed."""

    api_base: str | None
    api_key: str | None
    api_secret: str | None
    flow_id: str | None

    def is_complete(self) -> bool:
        """Check only whether all runtime values are non-blank without returning them."""
        return all(_has_text(value) for value in (self.api_base, self.api_key, self.api_secret, self.flow_id))


class XingchenCallState(str, Enum):
    """Internal adapter result state, distinct from a public AgentResponse status."""

    SUCCESS = "success"
    BLOCKED = "blocked"
    FAILED = "failed"


class XingchenAg01CallResult(BaseModel):
    """Safe adapter result with no raw external envelope or runtime configuration."""

    model_config = ConfigDict(extra="forbid")

    call_state: XingchenCallState
    agent_response: AgentResponse | None
    response_json: str | None
    errors: list[ErrorItem] = Field(default_factory=list)


class XingchenAg01Client:
    """Send exactly one injected-client request and strictly validate a nested AG01 response."""

    def __init__(self, config: XingchenAg01Config, http_client: httpx.Client) -> None:
        self._config = config
        self._http_client = http_client

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        """Perform one non-streaming workflow call; this method deliberately has no retry loop."""
        if not isinstance(agent_request, AgentRequest):
            return _schema_failure("request_instance_invalid")
        if not self._config.is_complete():
            return _failure(
                XingchenCallState.BLOCKED,
                ErrorCode.AGENT_UNAVAILABLE,
                "AG01 runtime configuration is unavailable.",
                recoverable=True,
                suggested_action="Provide the required AG01 runtime configuration before calling.",
            )

        request_json = agent_request.model_dump_json()
        body = {
            "flow_id": self._config.flow_id,
            "uid": agent_request.session_id,
            "parameters": {
                "request_json": request_json,
                "AGENT_USER_INPUT": agent_request.user_query,
            },
            "ext": {"bot_id": "AG00_Zhiyan_Main", "caller": "workflow"},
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
                "The AG01 workflow call timed out.",
                recoverable=True,
                suggested_action="Retry only after the caller evaluates workflow idempotency.",
            )
        except httpx.RequestError:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                "The AG01 workflow transport failed.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
            )

        if not 200 <= response.status_code < 300:
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                "The AG01 workflow returned a non-success HTTP status.",
                recoverable=True,
                suggested_action="Check workflow availability before trying again.",
            )
        try:
            outer_response = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return _schema_failure("outer_json_invalid")
        if _workflow_business_failed(outer_response):
            return _failure(
                XingchenCallState.FAILED,
                ErrorCode.SUBFLOW_FAILED,
                "The AG01 workflow reported a business failure.",
                recoverable=True,
                suggested_action="Check the workflow result before trying again.",
            )

        response_json = _find_agent_response_json(outer_response)
        if response_json is None:
            return _schema_failure("agent_response_missing")
        try:
            agent_response = AgentResponse.model_validate_json(response_json)
        except ValueError:
            return _schema_failure("agent_response_invalid")
        if not _response_matches_request(agent_request, agent_response):
            return _schema_failure("response_correlation_mismatch")

        serialized_response = agent_response.model_dump_json()
        return XingchenAg01CallResult(
            call_state=XingchenCallState.SUCCESS,
            agent_response=agent_response,
            response_json=serialized_response,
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
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                return _find_agent_response_json(json.loads(candidate), depth + 1)
            except json.JSONDecodeError:
                return None
    return None


def _response_matches_request(agent_request: AgentRequest, agent_response: AgentResponse) -> bool:
    """Require the public association fields and the fixed AG01 identity to match exactly."""
    return (
        agent_response.schema_version == "1.0.0"
        and agent_response.request_id == agent_request.request_id
        and agent_response.trace_id == agent_request.trace_id
        and agent_response.project_id == agent_request.project_id
        and agent_response.base_project_version == agent_request.base_project_version
        and agent_response.agent_id == AG01_AGENT_ID
        and agent_response.task_type is AG01_TASK_TYPE
    )


def _schema_failure(category: str) -> XingchenAg01CallResult:
    """Return a sanitized public validation error without echoing external response values."""
    return _failure(
        XingchenCallState.FAILED,
        ErrorCode.SCHEMA_VALIDATION_FAILED,
        "The AG01 workflow response failed schema validation.",
        recoverable=True,
        suggested_action=f"Resolve the safe response category: {category}.",
    )


def _failure(
    call_state: XingchenCallState,
    error_code: ErrorCode,
    message: str,
    *,
    recoverable: bool,
    suggested_action: str,
) -> XingchenAg01CallResult:
    """Build a safe public error item without endpoint, credential, flow, or raw-response data."""
    return XingchenAg01CallResult(
        call_state=call_state,
        agent_response=None,
        response_json=None,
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
