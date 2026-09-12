"""Minimal Spark HTTP connectivity probe.

This probe deliberately sends no project/chat history.  It reads credentials
through the shared Settings object and prints only an allow-listed summary.
Network access is disabled unless ``--real`` is supplied explicitly.
"""

from __future__ import annotations

import argparse
from typing import Any

import httpx

from app.core.config import get_settings


def _endpoint(base: str | None) -> str | None:
    if not base:
        return None
    value = base.rstrip("/")
    return value if value.endswith("/chat/completions") else value + "/chat/completions"


def _category_for_status(status: int | None) -> str | None:
    if status is None:
        return "transport_error"
    return None if 200 <= status < 300 else "http_non_2xx"


def probe(*, real: bool) -> dict[str, Any]:
    settings = get_settings()
    endpoint = _endpoint(settings.spark_api_base)
    if not endpoint or not settings.spark_router_api_password:
        return {
            "call_state": "not_called",
            "contract_valid": False,
            "failure_category": "configuration_missing",
        }
    if not real:
        return {"call_state": "not_called", "contract_valid": True, "network_enabled": False}

    payload = {
        "model": settings.spark_router_model or "4.0Ultra",
        "messages": [{"role": "user", "content": "连通性测试，请仅回复：OK"}],
        "temperature": 0,
        "max_tokens": 16,
        "stream": False,
    }
    try:
        with httpx.Client(timeout=settings.spark_router_timeout_seconds) as client:
            response = client.post(
                endpoint,
                json=payload,
                headers={
                    "Authorization": f"Bearer {settings.spark_router_api_password}",
                    "Content-Type": "application/json",
                },
            )
        status = response.status_code
        if not 200 <= status < 300:
            return {
                "call_state": "failed",
                "contract_valid": False,
                "http_status": status,
                "failure_category": _category_for_status(status),
            }
        try:
            outer = response.json()
        except ValueError:
            return {
                "call_state": "failed",
                "contract_valid": False,
                "http_status": status,
                "failure_category": "outer_json_invalid",
            }
        choices = outer.get("choices") if isinstance(outer, dict) else None
        content = choices[0].get("message", {}).get("content") if choices else None
        provider_code = outer.get("code") if isinstance(outer, dict) else None
        if provider_code not in (None, 0):
            return {
                "call_state": "failed",
                "contract_valid": False,
                "http_status": status,
                "failure_category": "workflow_business_failure",
                "provider_code": provider_code if isinstance(provider_code, int) else None,
            }
        return {
            "call_state": "success" if isinstance(content, str) and content.strip() else "failed",
            "contract_valid": isinstance(content, str) and bool(content.strip()),
            "http_status": status,
            "response_present": isinstance(content, str) and bool(content.strip()),
            "failure_category": None if isinstance(content, str) and content.strip() else "response_missing",
        }
    except httpx.TimeoutException:
        return {"call_state": "failed", "contract_valid": False, "failure_category": "timeout"}
    except httpx.RequestError:
        return {"call_state": "failed", "contract_valid": False, "failure_category": "transport_error"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Spark 最小连通性测试（不携带上下文）")
    parser.add_argument("--real", action="store_true", help="实际发送一次最小请求；默认零网络")
    args = parser.parse_args()
    result = probe(real=args.real)
    print(result)
    return 0 if result.get("call_state") in {"success", "not_called"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
