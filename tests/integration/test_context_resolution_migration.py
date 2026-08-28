"""AG00 context resolution against a temporary Alembic-migrated SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject, SessionState
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.entry import Ag00UserInput
from app.services.context_resolution import resolve_project_context


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def entry(session_id: str, project_id: str | None = None) -> Ag00UserInput:
    return Ag00UserInput(user_query="脱敏集成入口请求", session_id=session_id, project_id=project_id)


def test_context_resolution_uses_real_migrated_projects_and_session_state_tables(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'context_resolution_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    session_id = "SESSION-CONTEXT-INTEGRATION"
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            first = resolve_project_context(entry(session_id), repository)
            assert first.project_context is not None
            first_project_id = first.project_context.project_id
            session.commit()

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            restored = resolve_project_context(entry(session_id), repository)
            assert restored.resolution_source.value == "session_restore"
            assert restored.project_context is not None
            assert restored.project_context.project_id == first_project_id
            explicit = repository.create_project(
                project_id="PRJ-CONTEXT-INTEGRATION-EXPLICIT",
                project_name="脱敏显式项目",
                owner_display_name="测试用户",
            )
            selected = resolve_project_context(entry(session_id, explicit.project_id), repository)
            assert selected.resolution_source.value == "explicit_project"
            assert selected.project_context is not None
            assert selected.project_context.project_id == explicit.project_id
            session.commit()

        with session_factory() as session:
            session_state = session.get(SessionState, session_id)
            assert session_state is not None
            assert session_state.project_id == "PRJ-CONTEXT-INTEGRATION-EXPLICIT"
            assert session.scalar(select(func.count()).select_from(Project)) == 2
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
            assert session.scalar(select(func.count()).select_from(AgentTrace)) == 0
    finally:
        engine.dispose()
