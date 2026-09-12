"""Alembic integration test for the exact P2-1 SQLite table set."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.core.config import Settings
from app.persistence.database import create_database_engine
from app.persistence.models import Project


PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = {
    "alembic_version",
    "projects",
    "project_objects",
    "pending_updates",
    "agent_traces",
    "session_state",
    "users",
    "auth_sessions",
    "agent_tasks",
    "chats",
    "chat_messages",
    "agent_runs",
    "project_files",
}


def test_upgrade_head_creates_exactly_the_projectmemory_table_set(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'projectmemory_migration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)

    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    try:
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
        with engine.begin() as connection:
            connection.execute(
                Project.__table__.insert().values(
                    project_id="PRJ-MIGRATION-0001",
                    project_version=1,
                    project_name="脱敏迁移测试项目",
                    owner_display_name="测试用户",
                    research_domain_json=[],
                    project_stage="new",
                    project_status="active",
                    research_topic=None,
                    research_background=None,
                    research_objective=None,
                    research_constraints_json=[],
                    privacy_json={},
                )
            )
            nullable_values = connection.execute(
                text(
                    "SELECT research_topic, research_background, research_objective "
                    "FROM projects WHERE project_id = 'PRJ-MIGRATION-0001'"
                )
            ).one()
            assert tuple(nullable_values) == (None, None, None)
    finally:
        engine.dispose()

    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    try:
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="contain SQL NULL values"):
        command.downgrade(config, "p2_01_projectmemory")
