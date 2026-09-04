"""Small server-side Spark chat client for general assistance messages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class SparkChatConfig:
    api_base: str | None
    api_password: str | None
    model: str = "4.0Ultra"
    temperature: float = 0.2
    timeout_seconds: int = 60


class SparkChatClient:
    def __init__(self, config: SparkChatConfig) -> None:
        self.config = config

    def complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        if not self.config.api_base or not self.config.api_password:
            raise RuntimeError("spark_configuration_missing")
        endpoint = self.config.api_base.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "stream": False,
        }
        with httpx.Client(timeout=self.config.timeout_seconds) as client:
            response = client.post(
                endpoint,
                json=payload,
                headers={"Authorization": f"Bearer {self.config.api_password}", "Content-Type": "application/json"},
            )
            response.raise_for_status()
            outer = response.json()
        choices = outer.get("choices") if isinstance(outer, dict) else None
        content = choices[0].get("message", {}).get("content") if choices else None
        if not isinstance(content, str):
            raise RuntimeError("spark_invalid_response")
        return {"content": content, "model": outer.get("model") or self.config.model}
