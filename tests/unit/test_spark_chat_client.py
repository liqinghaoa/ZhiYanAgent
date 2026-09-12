"""Offline Spark client protocol and safe failure classification tests."""

from __future__ import annotations

import httpx
import pytest

from app.services.spark_chat import SparkChatClient, SparkChatConfig, SparkChatError


class _FakeClient:
    def __init__(self, response: httpx.Response | Exception):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, *_args, **_kwargs):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def test_spark_request_bounds_explanatory_output(monkeypatch) -> None:
    captured = {}

    class _RecordingClient(_FakeClient):
        def post(self, *args, **kwargs):
            captured.update(kwargs)
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "Client", lambda **_kwargs: _RecordingClient(None))
    result = SparkChatClient(SparkChatConfig(api_base="https://spark.invalid/v1", api_password="secret")).complete(
        [{"role": "user", "content": "解释研究空白"}]
    )
    assert result["content"] == "ok"
    assert captured["json"]["max_tokens"] == 2048
    assert captured["json"]["stream"] is False


def test_spark_configuration_missing_is_safe() -> None:
    with pytest.raises(RuntimeError, match="spark_configuration_missing"):
        SparkChatClient(SparkChatConfig(api_base=None, api_password=None)).complete([])


@pytest.mark.parametrize(
    ("response", "category"),
    [
        (httpx.Response(401), "http_non_2xx"),
        (httpx.Response(200, content=b"not-json"), "outer_json_invalid"),
        (httpx.Response(200, json={"choices": []}), "response_missing"),
    ],
)
def test_spark_http_failures_are_classified_without_body_leak(monkeypatch, response, category) -> None:
    monkeypatch.setattr(httpx, "Client", lambda **_kwargs: _FakeClient(response))
    with pytest.raises(SparkChatError) as raised:
        SparkChatClient(SparkChatConfig(api_base="https://spark.invalid/v1", api_password="secret")).complete([])
    assert raised.value.category == category
    assert "secret" not in str(raised.value)
