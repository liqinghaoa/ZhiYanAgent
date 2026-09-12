"""Offline tests for the optional Spark Router boundary."""

from __future__ import annotations

import json

import httpx

from app.schemas.router import RoutingInput
from app.services.router import DeterministicRouter
from app.services.spark_router import SparkRouterClient, SparkRouterConfig


def routing_input(**changes: object) -> RoutingInput:
    values: dict[str, object] = {
        "task_type": "research_insight",
        "project_id": "PRJ-SPARK-0001",
        "project_stage": "research_positioning",
        "research_topic": "脱敏研究主题",
        "research_background": "脱敏研究背景",
        "requested_tasks": ["research_gap"],
    }
    values.update(changes)
    return RoutingInput.model_validate(values)


def spark_client(handler) -> SparkRouterClient:
    transport = httpx.MockTransport(handler)
    return SparkRouterClient(
        SparkRouterConfig(
            api_base="https://spark.example.test/v1/chat/completions",
            api_password="test-password",
            model="4.0Ultra",
        ),
        httpx.Client(transport=transport),
    )


def valid_outer() -> dict:
    decision = DeterministicRouter().decide(routing_input()).model_dump(mode="json")
    return {"code": 0, "choices": [{"message": {"content": json.dumps(decision)}}]}


def test_valid_json_decision_is_accepted_and_request_is_openai_compatible() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["authorization"] = request.headers["authorization"]
        return httpx.Response(200, json=valid_outer())

    client = spark_client(handler)
    try:
        decision = client.decide(routing_input())
    finally:
        client._http_client.close()
    assert decision.route_target.value == "AG01_ResearchInsight"
    assert captured["body"]["model"] == "4.0Ultra"
    assert captured["body"]["stream"] is False
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["authorization"] == "Bearer test-password"


def test_timeout_falls_back_without_exposing_model_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("offline timeout", request=request)

    client = spark_client(handler)
    try:
        decision = client.decide(routing_input())
    finally:
        client._http_client.close()
    assert decision == DeterministicRouter().decide(routing_input())


def test_invalid_model_json_and_non_2xx_fall_back() -> None:
    for response in (
        httpx.Response(200, json={"code": 0, "choices": [{"message": {"content": "not-json"}}]}),
        httpx.Response(401, json={"error": {"message": "redacted"}}),
    ):
        client = spark_client(lambda request, response=response: response)
        try:
            decision = client.decide(routing_input())
        finally:
            client._http_client.close()
        assert decision == DeterministicRouter().decide(routing_input())


def test_local_policy_wins_when_model_claims_ready_with_missing_background() -> None:
    local_input = routing_input(research_background=None)
    model_decision = DeterministicRouter().decide(routing_input()).model_dump(mode="json")

    client = spark_client(
        lambda request: httpx.Response(
            200,
            json={"code": 0, "choices": [{"message": {"content": json.dumps(model_decision)}}]},
        )
    )
    try:
        decision = client.decide(local_input)
    finally:
        client._http_client.close()
    assert decision.required_fields_complete is False
    assert decision.missing_fields == ["payload.research_background_or_document"]
