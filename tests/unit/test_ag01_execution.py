"""Offline AG00 execution tests with injected adapter results and temporary SQLite."""

from __future__ import annotations

import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.adapters.xingchen.ag01_client import XingchenAg01CallResult, XingchenCallState
from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode, ResponseStatus, TaskType
from app.services import ag01_execution as execution_module
from app.services.ag01_execution import MemoryUpdateStagingState, execute_ag01_request


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"


class StaticClient:
    """Offline injected AG01 result source; it never uses httpx or Settings."""

    def __init__(self, result: XingchenAg01CallResult) -> None:
        self.result = result
        self.calls = 0

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        self.calls += 1
        return self.result


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'ag01_execution_unit.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def request() -> AgentRequest:
    return AgentRequest(
        schema_version="1.0.0",
        request_id="REQ-EXEC-MOCK-0001",
        trace_id="TRC-EXEC-MOCK-0001",
        project_id="PRJ-EXEC-MOCK-0001",
        base_project_version=1,
        session_id="SESSION-EXEC-MOCK-0001",
        task_type="research_insight",
        user_query="脱敏离线执行请求",
        input_files=[],
        context_snapshot={"project_id": "PRJ-EXEC-MOCK-0001", "project_version": 1},
        payload={"research_topic": "脱敏主题"},
        requested_output={"language": "zh-CN", "formats": ["structured_json"], "citation_required": True},
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at=datetime(2026, 7, 11, 10, 0, tzinfo=timezone.utc),
    )


def fixture_response() -> AgentResponse:
    return AgentResponse.model_validate_json(
        (FIXTURES / "ag01_execution_mock_partial_success.json").read_text(encoding="utf-8")
    )


def success_result(response: AgentResponse) -> XingchenAg01CallResult:
    return XingchenAg01CallResult(
        call_state=XingchenCallState.SUCCESS,
        agent_response=response,
        response_json=response.model_dump_json(),
        errors=[],
    )


def failure_result(
    error_code: ErrorCode, call_state: XingchenCallState = XingchenCallState.FAILED
) -> XingchenAg01CallResult:
    return XingchenAg01CallResult(
        call_state=call_state,
        agent_response=None,
        response_json=None,
        errors=[
            ErrorItem(
                error_code=error_code,
                message="脱敏离线适配器失败。",
                field=None,
                recoverable=True,
                suggested_action="离线测试。",
            )
        ],
    )


def create_project(repository: ProjectMemoryRepository) -> None:
    repository.create_project(
        project_id=request().project_id,
        project_name="脱敏执行项目",
        owner_display_name="测试用户",
    )


def count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_partial_success_trace_and_pending_staging_leave_version_and_objects_unchanged(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            client = StaticClient(success_result(fixture_response()))

            result = execute_ag01_request(request(), client=client, repository=repository, session=session)

            assert client.calls == 1
            assert result.staging_state is MemoryUpdateStagingState.STAGED
            assert result.staged_update_ids == ("UPD-EXEC-MOCK-0001",)
            trace = session.get(AgentTrace, request().trace_id)
            pending = session.get(PendingUpdate, "UPD-EXEC-MOCK-0001")
            project = session.get(Project, request().project_id)
            assert trace is not None and trace.call_status == "success"
            assert trace.request_json == request().model_dump(mode="json")
            assert trace.response_json == fixture_response().model_dump(mode="json")
            assert pending is not None and pending.processing_status == "pending"
            assert pending.request_id == request().request_id and pending.trace_id == request().trace_id
            assert project is not None and project.project_version == 1
            assert count(session, ProjectObject) == 0
    finally:
        engine.dispose()


def test_partial_success_without_memory_updates_writes_trace_only(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            empty_response = fixture_response().model_copy(update={"memory_updates": []})

            result = execute_ag01_request(
                request(), client=StaticClient(success_result(empty_response)), repository=repository, session=session
            )

            assert result.staging_state is MemoryUpdateStagingState.NOT_APPLICABLE
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 0
            assert session.get(Project, request().project_id).project_version == 1  # type: ignore[union-attr]
    finally:
        engine.dispose()


@pytest.mark.parametrize("response_status", ["need_user_input", "failed", "blocked"])
def test_non_output_response_statuses_trace_without_staging(tmp_path: Path, response_status: str) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            response = fixture_response().model_copy(
                update={"status": ResponseStatus(response_status), "memory_updates": []}
            )

            result = execute_ag01_request(
                request(), client=StaticClient(success_result(response)), repository=repository, session=session
            )

            assert result.staging_state is MemoryUpdateStagingState.NOT_APPLICABLE
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 0
            assert count(session, ProjectObject) == 0
            assert session.get(Project, request().project_id).project_version == 1  # type: ignore[union-attr]
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("error_code", "call_state"),
    [
        (ErrorCode.AGENT_UNAVAILABLE, XingchenCallState.BLOCKED),
        (ErrorCode.WORKFLOW_TIMEOUT, XingchenCallState.FAILED),
        (ErrorCode.SUBFLOW_FAILED, XingchenCallState.FAILED),
        (ErrorCode.SCHEMA_VALIDATION_FAILED, XingchenCallState.FAILED),
    ],
)
def test_adapter_failures_write_safe_trace_without_staging(
    tmp_path: Path, error_code: ErrorCode, call_state: XingchenCallState
) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)

            result = execute_ag01_request(
                request(),
                client=StaticClient(failure_result(error_code, call_state)),
                repository=repository,
                session=session,
            )

            trace = session.get(AgentTrace, request().trace_id)
            assert result.staging_state is MemoryUpdateStagingState.NOT_APPLICABLE
            assert trace is not None
            assert trace.response_json is None
            assert trace.error_code == error_code.value
            assert trace.error_message == json.dumps(
                {"call_status": call_state.value, "error_codes": [error_code.value]},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            assert count(session, PendingUpdate) == 0
            assert session.get(Project, request().project_id).project_version == 1  # type: ignore[union-attr]
    finally:
        engine.dispose()


def test_duplicate_update_id_rejects_staging_but_keeps_trace(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            repository.stage_memory_updates(
                request().project_id,
                fixture_response().memory_updates,
                request_id="REQ-EXISTING-0001",
                trace_id="TRC-EXISTING-0001",
            )
            session.commit()

            result = execute_ag01_request(
                request(), client=StaticClient(success_result(fixture_response())), repository=repository, session=session
            )

            assert result.staging_state is MemoryUpdateStagingState.REJECTED
            assert result.errors[0].error_code is ErrorCode.INVALID_REQUEST
            assert session.get(AgentTrace, request().trace_id) is not None
            assert count(session, PendingUpdate) == 1
            assert count(session, ProjectObject) == 0
            assert session.get(Project, request().project_id).project_version == 1  # type: ignore[union-attr]
    finally:
        engine.dispose()


def test_update_version_or_response_project_mismatch_rejects_staging_but_keeps_trace(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            stale_update = fixture_response().model_copy(
                update={
                    "memory_updates": [
                        fixture_response().memory_updates[0].model_copy(update={"base_project_version": 2})
                    ]
                }
            )
            stale = execute_ag01_request(
                request(), client=StaticClient(success_result(stale_update)), repository=repository, session=session
            )
            assert stale.staging_state is MemoryUpdateStagingState.REJECTED
            assert stale.errors[0].error_code is ErrorCode.PROJECT_VERSION_CONFLICT
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 0

            session.rollback()
            create_project(repository)
            mismatched_project = fixture_response().model_copy(update={"project_id": "PRJ-EXEC-OTHER-0001"})
            mismatch = execute_ag01_request(
                request(), client=StaticClient(success_result(mismatched_project)), repository=repository, session=session
            )
            assert mismatch.staging_state is MemoryUpdateStagingState.REJECTED
            assert mismatch.errors[0].error_code is ErrorCode.INVALID_REQUEST
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 0
            assert count(session, ProjectObject) == 0
    finally:
        engine.dispose()


def test_demo_only_result_updates_must_preserve_the_boundary_before_staging(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            demo_request = request().model_copy(
                update={
                    "task_type": TaskType.RESULT_VALIDATION,
                    "payload": {"structured_results": [{"experiment_id": "EXP-DEMO-001", "value": 0.81, "demo_only": True}]},
                }
            )
            result_update = fixture_response().memory_updates[0].model_copy(
                update={
                    "target_collection": "results",
                    "target_object_id": "RES-DEMO-001",
                    "new_value": {"result_id": "RES-DEMO-001", "value": 0.81},
                }
            )
            demo_response = fixture_response().model_copy(
                update={"task_type": TaskType.RESULT_VALIDATION, "memory_updates": [result_update]}
            )

            result = execute_ag01_request(
                demo_request, client=StaticClient(success_result(demo_response)), repository=repository, session=session
            )

            assert result.staging_state is MemoryUpdateStagingState.REJECTED
            assert result.errors[0].error_code is ErrorCode.INVALID_REQUEST
            assert count(session, PendingUpdate) == 0
    finally:
        engine.dispose()


def test_explicit_rollback_reverts_trace_and_staged_update_together(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            session.commit()
            execute_ag01_request(
                request(), client=StaticClient(success_result(fixture_response())), repository=repository, session=session
            )
            session.rollback()

        with session_factory() as verification_session:
            assert verification_session.get(AgentTrace, request().trace_id) is None
            assert verification_session.get(PendingUpdate, "UPD-EXEC-MOCK-0001") is None
            project = verification_session.get(Project, request().project_id)
            assert project is not None and project.project_version == 1
            assert count(verification_session, ProjectObject) == 0
    finally:
        engine.dispose()


def test_trace_uses_only_public_contract_json_and_safe_failure_summary(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository)
            execute_ag01_request(
                request(),
                client=StaticClient(failure_result(ErrorCode.SUBFLOW_FAILED)),
                repository=repository,
                session=session,
            )
            trace = session.get(AgentTrace, request().trace_id)
            assert trace is not None
            serialized_trace = json.dumps(
                {
                    "request_json": trace.request_json,
                    "response_json": trace.response_json,
                    "error_message": trace.error_message,
                },
                ensure_ascii=False,
            ).lower()
            for forbidden in ("authorization", "api_key", "api_secret", "flow_id", "api_base", "headers", "endpoint"):
                assert forbidden not in serialized_trace
    finally:
        engine.dispose()


def test_execution_service_has_no_config_http_or_network_dependency() -> None:
    source = inspect.getsource(execution_module)
    assert "app.core.config" not in source
    assert "httpx" not in source
    assert ".env" not in source
