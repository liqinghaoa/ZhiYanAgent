"""Offline tests for the frozen public v1.0.0 transport contract."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import FileRef, MemoryUpdate
from app.schemas.enums import PrivacyLevel


FIXTURES_DIR = Path(__file__).parents[1] / "fixtures"


def load_fixture(name: str) -> dict[str, object]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_valid_agent_request_parses_and_preserves_snake_case() -> None:
    request = AgentRequest.model_validate(load_fixture("agent_request_valid.json"))

    serialized = request.model_dump(mode="json")

    assert serialized["request_id"] == "REQ-TEST-0001"
    assert "requestId" not in serialized
    assert serialized["session_id"] is None
    assert serialized["input_files"] == []
    assert serialized["requested_output"] is None


def test_valid_need_user_input_response_with_missing_field_error_parses() -> None:
    response = AgentResponse.model_validate(load_fixture("agent_response_valid.json"))

    assert response.status.value == "need_user_input"
    assert response.errors[0].error_code.value == "E101_MISSING_REQUIRED_FIELD"


def test_valid_memory_update_parses() -> None:
    update = MemoryUpdate.model_validate(load_fixture("memory_update_valid.json"))

    assert update.operation.value == "append"


def test_missing_required_agent_response_field_fails() -> None:
    payload = load_fixture("agent_response_valid.json")
    payload.pop("response_id")

    with pytest.raises(ValidationError):
        AgentResponse.model_validate(payload)


def test_invalid_status_from_fixture_fails() -> None:
    with pytest.raises(ValidationError):
        AgentResponse.model_validate(load_fixture("agent_response_invalid.json"))


def test_invalid_task_type_delete_operation_and_error_code_fail() -> None:
    request_payload = load_fixture("agent_request_valid.json")
    request_payload["task_type"] = "not_a_task"
    with pytest.raises(ValidationError):
        AgentRequest.model_validate(request_payload)

    memory_payload = load_fixture("memory_update_valid.json")
    memory_payload["operation"] = "delete"
    with pytest.raises(ValidationError):
        MemoryUpdate.model_validate(memory_payload)

    response_payload = load_fixture("agent_response_valid.json")
    response_payload["errors"] = [
        {
            "error_code": "E999_UNKNOWN",
            "message": "固定的无效错误码。",
            "field": None,
            "recoverable": False,
            "suggested_action": None,
        }
    ]
    with pytest.raises(ValidationError):
        AgentResponse.model_validate(response_payload)


def test_invalid_id_prefix_and_unknown_top_level_field_fail() -> None:
    wrong_id_payload = load_fixture("agent_request_valid.json")
    wrong_id_payload["request_id"] = "BAD-TEST-0001"
    with pytest.raises(ValidationError):
        AgentRequest.model_validate(wrong_id_payload)

    unknown_field_payload = load_fixture("agent_request_valid.json")
    unknown_field_payload["undocumented_field"] = "must fail"
    with pytest.raises(ValidationError):
        AgentRequest.model_validate(unknown_field_payload)


def test_sensitive_rejected_remains_a_valid_privacy_level() -> None:
    file_ref = FileRef.model_validate(
        {
            "file_id": "FILE-TEST-0001",
            "file_name": "deidentified-reference.pdf",
            "mime_type": "application/pdf",
            "file_url": "local-reference",
            "privacy_level": "sensitive_rejected",
            "purpose": "literature_input",
        }
    )

    assert file_ref.privacy_level is PrivacyLevel.SENSITIVE_REJECTED
    assert file_ref.model_dump(mode="json")["privacy_level"] == "sensitive_rejected"
