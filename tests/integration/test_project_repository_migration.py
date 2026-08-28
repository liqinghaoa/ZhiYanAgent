"""Repository integration test against a temporary Alembic-migrated SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, ProjectObject, SessionState
from app.persistence.repositories import ProjectMemoryRepository


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_repository_create_commit_and_reload_use_the_real_migrated_tables(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'project_repository_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")

    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            created = repository.create_project(
                project_id="PRJ-INTEGRATION-0001",
                project_name="脱敏集成项目",
                owner_display_name="测试用户",
                research_domain=["machine_learning"],
            )
            session.commit()
            assert created.project_id == "PRJ-INTEGRATION-0001"

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            context = repository.get_project_context("PRJ-INTEGRATION-0001")

            assert context is not None
            assert context.project_name == "脱敏集成项目"
            assert context.research_domain == ["machine_learning"]
            assert context.research_topic is None
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
            assert session.scalar(select(func.count()).select_from(AgentTrace)) == 0
            assert session.scalar(select(func.count()).select_from(SessionState)) == 0
    finally:
        engine.dispose()
