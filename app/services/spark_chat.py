"""Small server-side Spark chat client for general assistance messages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


class SparkChatError(RuntimeError):
    """Safe Spark failure carrying only a category and optional HTTP status."""

    def __init__(self, category: str, http_status: int | None = None) -> None:
        super().__init__(category)
        self.category = category
        self.http_status = http_status


@dataclass(frozen=True)
class SparkChatConfig:
    api_base: str | None
    api_password: str | None
    model: str = "4.0Ultra"
    temperature: float = 0.2
    # Explanatory follow-ups are short; bounding output prevents the provider
    # from combining its Ultra default (32K) with a long conversation context.
    max_tokens: int = 2048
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
        messages = self._normalize_messages(messages)
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": False,
        }
        with httpx.Client(timeout=self.config.timeout_seconds) as client:
            response = client.post(
                endpoint,
                json=payload,
                headers={"Authorization": f"Bearer {self.config.api_password}", "Content-Type": "application/json"},
            )
            if not 200 <= response.status_code < 300:
                raise SparkChatError("http_non_2xx", response.status_code)
            try:
                outer = response.json()
            except ValueError as error:
                raise SparkChatError("outer_json_invalid", response.status_code) from error
        choices = outer.get("choices") if isinstance(outer, dict) else None
        content = choices[0].get("message", {}).get("content") if choices else None
        if not isinstance(content, str) or not content.strip():
            raise SparkChatError("response_missing", response.status_code)
        return {"content": content, "model": outer.get("model") or self.config.model}

    @staticmethod
    def _normalize_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
        """P034：讯飞 Spark 网关要求 system 只能是第一条消息（NotFirstSystemError, code 10049）。

        AG00 的组装链（助手人设 + context_assembler 的上轮 Agent 结果摘要）可能产出
        两条 system，凡 chat 存在 Agent 运行历史即触发网关 500。发送前把所有 system
        合并为第一条（content 换行拼接），其余消息保持原顺序。
        """
        systems = [m for m in messages if m.get("role") == "system"]
        rest = [m for m in messages if m.get("role") != "system"]
        if not systems:
            return list(messages)
        merged = {"role": "system", "content": "\n\n".join(str(m.get("content") or "") for m in systems)}
        return [merged, *rest]
