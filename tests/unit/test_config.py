from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from scripts.ag01_api_gate import ag01_gate_runtime_config, parse_workflow_endpoint


AG01_ENV_NAMES = (
    "XINGCHEN_WORKFLOW_API_BASE",
    "XINGCHEN_API_KEY",
    "XINGCHEN_API_SECRET",
    "AG01_FLOW_ID",
)


def test_loads_from_temporary_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "release")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("XINGCHEN_WORKFLOW_API_BASE", "https://example.test/workflow")
    monkeypatch.setenv("XINGCHEN_API_KEY", "test-key")
    monkeypatch.setenv("XINGCHEN_API_SECRET", "test-secret")
    monkeypatch.setenv("AG01_FLOW_ID", "test-flow")

    settings = Settings(_env_file=None)

    assert settings.app_env == "release"
    assert settings.ag01_missing_variable_names() == ()


def test_environment_overrides_temporary_dotenv(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("APP_ENV=dev\nLOG_LEVEL=INFO\n", encoding="utf-8")
    monkeypatch.setenv("APP_ENV", "release")

    settings = Settings(_env_file=dotenv)

    assert settings.app_env == "release"
    assert settings.log_level == "INFO"


def test_dotenv_values_are_loaded_without_quotes_whitespace_or_newlines(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in AG01_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "XINGCHEN_WORKFLOW_API_BASE= https://example.test/workflow \n"
        "XINGCHEN_API_KEY=\"test-key\"\n"
        "XINGCHEN_API_SECRET='test-secret'\n"
        "AG01_FLOW_ID= test-flow \n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=dotenv)

    assert settings.xingchen_workflow_api_base == "https://example.test/workflow"
    assert settings.xingchen_api_key == "test-key"
    assert settings.xingchen_api_secret == "test-secret"
    assert settings.ag01_flow_id == "test-flow"


def test_ag01_adapter_uses_the_established_settings_fields() -> None:
    settings = Settings(
        XINGCHEN_WORKFLOW_API_BASE="https://example.test/workflow/v1/chat/completions",
        XINGCHEN_API_KEY="test-key",
        XINGCHEN_API_SECRET="test-secret",
        AG01_FLOW_ID="test-flow",
        XINGCHEN_CONNECT_TIMEOUT_SECONDS=7,
        XINGCHEN_READ_TIMEOUT_SECONDS=99,
        _env_file=None,
    )

    runtime = ag01_gate_runtime_config(settings)

    assert runtime.missing_variable_names() == ()
    assert runtime.connect_timeout_seconds == 7
    assert runtime.read_timeout_seconds == 99
    assert runtime.api_key == "test-key"
    assert runtime.api_secret == "test-secret"
    assert runtime.flow_id == "test-flow"


def test_api_base_host_and_path_match_the_official_demo() -> None:
    parsed = parse_workflow_endpoint("https://xingchen-api.xf-yun.com/workflow/v1/chat/completions")

    assert parsed.scheme == "https"
    assert parsed.hostname == "xingchen-api.xf-yun.com"
    assert parsed.path == "/workflow/v1/chat/completions"


def test_invalid_app_env_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(APP_ENV="invalid", _env_file=None)


def test_missing_ag01_variables_lists_names_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in AG01_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.ag01_missing_variable_names() == AG01_ENV_NAMES


def test_ag02_default_execution_budget_covers_the_published_complete_input_profile() -> None:
    settings = Settings(_env_file=None)

    assert settings.ag02_execution_timeout_seconds == 240


def test_safe_summary_never_contains_test_credential_values() -> None:
    settings = Settings(
        XINGCHEN_WORKFLOW_API_BASE="https://example.test/workflow",
        XINGCHEN_API_KEY="test-key-value",
        XINGCHEN_API_SECRET="test-secret-value",
        AG01_FLOW_ID="test-flow-value",
        _env_file=None,
    )

    rendered = str(settings.safe_summary())

    assert "test-key-value" not in rendered
    assert "test-secret-value" not in rendered
    assert "test-flow-value" not in rendered
    assert settings.safe_summary()["ag01_api_key_configured"] is True
