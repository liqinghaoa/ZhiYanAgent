"""Offline integrity tests for P2-1 ProjectMemory ORM mappings."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.persistence.base import Base
from app.persistence.database import create_database_engine
from app.persistence.models import PendingUpdate, Project, ProjectObject


PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_BUSINESS_TABLES = {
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


def temporary_sqlite_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'projectmemory_models.db').as_posix()}"


def upgraded_engine(tmp_path: Path):
    database_url = temporary_sqlite_url(tmp_path)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    return create_database_engine(database_url)


def valid_project_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "project_id": "PRJ-TEST-0001",
        "project_version": 1,
        "project_name": "脱敏测试项目",
        "owner_display_name": "测试用户",
        "research_domain_json": ["computer_vision"],
        "project_stage": "new",
        "project_status": "active",
        "research_topic": "脱敏主题",
        "research_background": "脱敏背景",
        "research_objective": "脱敏目标",
        "research_constraints_json": [],
        "privacy_json": {"contains_sensitive_data": False},
    }
    values.update(overrides)
    return values


def valid_project_object_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "object_id": "EVD-TEST-0001",
        "project_id": "PRJ-TEST-0001",
        "object_collection": "evidence",
        "object_type": "EvidenceItem",
        "object_status": "draft",
        "confirmation_status": "pending_user",
        "content_nature": "document_fact",
        "source_agent": "AG01_ResearchInsight",
        "source_agent_version": "0.1.0-dev",
        "schema_version": "1.0.0",
        "object_version": 1,
        "object_json": {},
    }
    values.update(overrides)
    return values


def test_five_business_tables_are_registered_on_the_single_base() -> None:
    assert set(Base.metadata.tables) == EXPECTED_BUSINESS_TABLES
    assert Project.__table__.metadata is Base.metadata
    assert ProjectObject.__table__.metadata is Base.metadata
    assert PendingUpdate.__table__.metadata is Base.metadata


def test_primary_key_unique_foreign_key_and_indexes_are_declared() -> None:
    project_objects = ProjectObject.__table__
    unique_column_sets = {
        tuple(constraint.columns.keys())
        for constraint in project_objects.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    foreign_keys = list(project_objects.foreign_keys)
    index_names = {index.name for index in project_objects.indexes}

    assert list(Project.__table__.primary_key.columns.keys()) == ["project_id"]
    assert ("project_id", "object_id") in unique_column_sets
    assert len(foreign_keys) == 1
    assert foreign_keys[0].target_fullname == "projects.project_id"
    assert foreign_keys[0].ondelete == "RESTRICT"
    assert {
        "ix_project_objects_project_collection",
        "ix_project_objects_project_status",
        "ix_project_objects_project_confirmation",
    } <= index_names


def test_project_and_object_version_database_constraints(tmp_path: Path) -> None:
    engine = upgraded_engine(tmp_path)
    try:
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(Project.__table__.insert().values(valid_project_values(project_version=0)))

        with engine.begin() as connection:
            connection.execute(Project.__table__.insert().values(valid_project_values()))

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    ProjectObject.__table__.insert().values(valid_project_object_values(object_version=0))
                )
    finally:
        engine.dispose()


def test_initial_project_research_fields_allow_sql_null_without_relaxing_other_checks(tmp_path: Path) -> None:
    engine = upgraded_engine(tmp_path)
    try:
        assert Project.__table__.c.research_topic.nullable is True
        assert Project.__table__.c.research_background.nullable is True
        assert Project.__table__.c.research_objective.nullable is True

        with engine.begin() as connection:
            connection.execute(
                Project.__table__.insert().values(
                    valid_project_values(
                        research_topic=None,
                        research_background=None,
                        research_objective=None,
                    )
                )
            )
            row = connection.execute(
                text(
                    "SELECT research_topic, research_background, research_objective "
                    "FROM projects WHERE project_id = 'PRJ-TEST-0001'"
                )
            ).one()
            assert tuple(row) == (None, None, None)

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(Project.__table__.insert().values(valid_project_values(project_version=0)))
    finally:
        engine.dispose()


def test_project_objects_have_no_physical_delete_field_and_foreign_keys_are_enforced(tmp_path: Path) -> None:
    engine = upgraded_engine(tmp_path)
    try:
        assert not any("delete" in column_name for column_name in ProjectObject.__table__.columns.keys())

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    ProjectObject.__table__.insert().values(
                        valid_project_object_values(project_id="PRJ-NOT-FOUND")
                    )
                )
    finally:
        engine.dispose()


def test_pending_update_processing_status_check_constraint(tmp_path: Path) -> None:
    engine = upgraded_engine(tmp_path)
    try:
        with engine.begin() as connection:
            connection.execute(Project.__table__.insert().values(valid_project_values()))

        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    PendingUpdate.__table__.insert().values(
                        update_id="UPD-TEST-0001",
                        project_id="PRJ-TEST-0001",
                        base_project_version=1,
                        request_id=None,
                        trace_id=None,
                        source_agent="AG01_ResearchInsight",
                        memory_update_json={},
                        processing_status="invalid",
                    )
                )
    finally:
        engine.dispose()
