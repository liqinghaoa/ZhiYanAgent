"""AG00 execution and pending staging against an Alembic-migrated temporary SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.adapters.xingchen.ag01_client import XingchenAg01CallResult, XingchenCallState
from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.agent import AgentRequest, AgentResponse
from app.services.ag01_execution import execute_ag01_request


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"


class StaticClient:
    def __init__(self, result: XingchenAg01CallResult) -> None:
        self._result = result

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        return self._result


def test_execution_trace_and_pending_update_persist_after_real_migration(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'ag01_execution_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    request = AgentRequest(
        schema_version="1.0.0",
        request_id="REQ-EXEC-MOCK-0001",
        trace_id="TRC-EXEC-MOCK-0001",
        project_id="PRJ-EXEC-MOCK-0001",
        base_project_version=1,
        session_id="SESSION-EXEC-MOCK-0001",
        task_type="research_insight",
        user_query="脱敏迁移执行请求",
        input_files=[],
        context_snapshot={},
        payload={},
        caller={"agent_id": "AG00_Zhiyan_Main", "agent_version": "0.2.0-dev"},
        created_at="2026-07-11T10:00:00+00:00",
    )
    response = AgentResponse.model_validate_json(
        (FIXTURES / "ag01_execution_mock_partial_success.json").read_text(encoding="utf-8")
    )
    call_result = XingchenAg01CallResult(
        call_state=XingchenCallState.SUCCESS,
        agent_response=response,
        response_json=response.model_dump_json(),
        errors=[],
    )
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id=request.project_id,
                project_name="脱敏迁移执行项目",
                owner_display_name="测试用户",
            )
            result = execute_ag01_request(
                request, client=StaticClient(call_result), repository=repository, session=session
            )
            assert result.staged_update_ids == ("UPD-EXEC-MOCK-0001",)
            session.commit()

        with session_factory() as session:
            trace = session.get(AgentTrace, request.trace_id)
            pending = session.get(PendingUpdate, "UPD-EXEC-MOCK-0001")
            project = session.get(Project, request.project_id)
            assert trace is not None and trace.response_id == response.response_id
            assert pending is not None and pending.processing_status == "pending"
            assert project is not None and project.project_version == 1
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
    finally:
        engine.dispose()
