from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def build_client() -> TestClient:
    settings = Settings(APP_ENV="dev", _env_file=None)
    return TestClient(create_app(settings))


def test_healthz_returns_the_stable_public_payload() -> None:
    response = build_client().get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "zhiyan-agent",
        "environment": "dev",
        "version": "0.1.0-dev",
    }


def test_healthz_never_returns_sensitive_configuration_fields() -> None:
    response = build_client().get("/healthz")
    rendered = response.text.lower()

    for forbidden in ("key", "secret", "token", "flow", "database_url", "api_base"):
        assert forbidden not in rendered


def test_unknown_path_returns_not_found() -> None:
    response = build_client().get("/not-a-route")

    assert response.status_code == 404
