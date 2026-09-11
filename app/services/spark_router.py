"""Optional Spark Ultra router client with a deterministic local safety policy."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.schemas.router import RouterDecision, RoutingInput
from app.services.router import DeterministicRouter


@dataclass(frozen=True)
class SparkRouterConfig:
    """Runtime values supplied by the application boundary; never persisted."""

    api_base: str | None
    api_password: str | None
    model: str = "4.0Ultra"
    temperature: float = 0.0
    max_tokens: int = 512

    def is_complete(self) -> bool:
        return bool(self.api_base and self.api_password and self.model)


class SparkRouterClient:
    """Call Spark for a constrained RouterDecision and fail closed to local policy.

    The client accepts only the public RouterDecision shape. Spark never receives
    credentials beyond the Authorization header and never writes project state.
    """

    def __init__(
        self,
        config: SparkRouterConfig,
        http_client: httpx.Client,
        *,
        fallback: DeterministicRouter | None = None,
    ) -> None:
        self._config = config
        self._http_client = http_client
        self._fallback = fallback or DeterministicRouter()

    def decide(self, routing_input: RoutingInput) -> RouterDecision:
        """Return a validated model decision only when it passes local policy checks."""
        local_decision = self._fallback.decide(routing_input)
        if not isinstance(routing_input, RoutingInput) or not self._config.is_complete():
            return local_decision

        body = self._request_body(routing_input)
        headers = {
            "Authorization": f"Bearer {self._config.api_password}",
            "Content-Type": "application/json",
        }
        try:
            response = self._http_client.post(self._config.api_base, json=body, headers=headers)
            if not 200 <= response.status_code < 300:
                return local_decision
            outer = response.json()
            if not isinstance(outer, dict) or outer.get("code", 0) not in (0, None):
                return local_decision
            content = _assistant_content(outer)
            if content is None:
                return local_decision
            candidate = RouterDecision.model_validate(_decode_json_content(content))
        except (httpx.TimeoutException, httpx.RequestError, ValueError, TypeError, json.JSONDecodeError):
            return local_decision

        return _locally_safe_decision(candidate, local_decision, routing_input)

    def _request_body(self, routing_input: RoutingInput) -> dict[str, Any]:
        return {
            "model": self._config.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是AG00的受限任务路由器。只输出合法JSON，不要输出Markdown。"
                        "字段必须完全符合RouterDecision；不要调用工具，不要编造项目对象。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "routing_input": routing_input.model_dump(mode="json"),
                            "allowed_route_targets": [
                                "AG01_ResearchInsight",
                                "AG02_ExperimentDesign",
                                "AG03_ResultValidation",
                                "AG04_AcademicOutput",
                                "AGENT_UNAVAILABLE",
                                "NEED_USER_INPUT",
                                "PROJECT_MEMORY_REVIEW",
                            ],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "temperature": self._config.temperature,
            "max_tokens": self._config.max_tokens,
            "stream": False,
            "response_format": {"type": "json_object"},
        }


def _assistant_content(outer: dict[str, Any]) -> str | dict[str, Any] | None:
    choices = outer.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    return content if isinstance(content, (str, dict)) else None


def _decode_json_content(content: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(content, dict):
        return content
    normalized = content.strip()
    if normalized.startswith("```") and normalized.endswith("```"):
        normalized = normalized[3:-3].strip()
        if normalized.lower().startswith("json"):
            normalized = normalized[4:].strip()
    decoded = json.loads(normalized)
    if not isinstance(decoded, dict):
        raise ValueError("Spark Router content must be a JSON object.")
    return decoded


def _locally_safe_decision(
    candidate: RouterDecision,
    local_decision: RouterDecision,
    routing_input: RoutingInput,
) -> RouterDecision:
    """Never let the model bypass deterministic required-field and scope checks."""
    if candidate.detected_task_type is not routing_input.task_type:
        return local_decision
    if not local_decision.required_fields_complete:
        return local_decision
    if candidate.decision_status is not local_decision.decision_status:
        return local_decision
    if candidate.route_target is not local_decision.route_target:
        return local_decision
    if candidate.missing_fields:
        return local_decision
    # Do not expose free-form model error text to callers or page responses.
    return candidate.model_copy(
        update={"errors": [], "suggested_next_agent": local_decision.suggested_next_agent}
    )
