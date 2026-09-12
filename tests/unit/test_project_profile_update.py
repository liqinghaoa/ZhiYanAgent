"""Offline tests for user-confirmed ProjectMemory header updates and version auditing."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import Project, ProjectObject
from app.persistence.repositories import (
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
)
from app.schemas.project import ProjectProfileUpdate, VersionRecord


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'project_profile_update.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def create_project(repository: ProjectMemoryRepository, project_id: str) -> None:
    repository.create_project(
        project_id=project_id,
        project_name="脱敏项目",
        owner_display_name="测试用户",
    )


def version_records(session, project_id: str) -> list[ProjectObject]:
    return list(
        session.scalars(
            select(ProjectObject)
            .where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection == "version_history",
            )
            .order_by(ProjectObject.created_at.asc(), ProjectObject.object_id.asc())
        )
    )


def test_empty_project_profile_update_increments_version_and_writes_contract_version_record(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-PROFILE-0001"
            create_project(repository, project_id)

            result = repository.update_project_profile(
                project_id,
                ProjectProfileUpdate(
                    base_project_version=1,
                    research_topic="脱敏研究主题",
                    research_background="脱敏研究背景",
                    research_objective="脱敏研究目标",
                ),
            )

            assert result.applied is True
            assert result.changed_fields == (
                "research_topic",
                "research_background",
                "research_objective",
            )
            assert result.project_context.project_version == 2
            assert result.project_context.research_topic == "脱敏研究主题"
            project = session.get(Project, project_id)
            assert project is not None and project.project_version == 2
            assert project.research_background == "脱敏研究背景"
            assert project.research_objective == "脱敏研究目标"
            records = version_records(session, project_id)
            assert len(records) == 1
            record = VersionRecord.model_validate(records[0].object_json)
            assert re.fullmatch(r"VER-\d{8}-\d{6}-[A-F0-9]{6}", record.version_record_id)
            assert record.project_version == 2
            assert record.previous_project_version == 1
            assert record.change_type == "update_project_profile"
            assert record.changed_object_ids == []
            assert record.change_summary == (
                "更新项目研究信息字段：research_topic, research_background, research_objective"
            )
            assert "脱敏研究主题" not in record.change_summary
            assert record.change_reason == "用户通过 AG00 补充项目基本研究信息"
            assert record.changed_by == "AG00_Zhiyan_Main"
            assert record.source_agent == "AG00_Zhiyan_Main"
            assert record.confirmation_status.value == "user_confirmed"
    finally:
        engine.dispose()


def test_partial_update_preserves_omitted_fields_and_constraints_can_be_replaced(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-PROFILE-0002"
            repository.create_project(
                project_id=project_id,
                project_name="脱敏项目",
                owner_display_name="测试用户",
                research_topic="原主题",
                research_background="原背景",
                research_objective="原目标",
                research_constraints=["原约束"],
            )
            first = repository.update_project_profile(
                project_id, ProjectProfileUpdate(base_project_version=1, research_background="新背景")
            )
            second = repository.update_project_profile(
                project_id,
                ProjectProfileUpdate(base_project_version=2, research_constraints=["约束一", "约束二"]),
            )

            project = session.get(Project, project_id)
            assert first.changed_fields == ("research_background",)
            assert second.changed_fields == ("research_constraints",)
            assert project is not None and project.project_version == 3
            assert project.research_topic == "原主题"
            assert project.research_background == "新背景"
            assert project.research_objective == "原目标"
            assert project.research_constraints_json == ["约束一", "约束二"]
            assert len(version_records(session, project_id)) == 2
    finally:
        engine.dispose()


def test_stale_version_rejects_without_mutating_project_or_creating_audit_record(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-PROFILE-0003"
            create_project(repository, project_id)

            with pytest.raises(ProjectVersionConflictError):
                repository.update_project_profile(
                    project_id,
                    ProjectProfileUpdate(base_project_version=2, research_topic="不应写入"),
                )

            project = session.get(Project, project_id)
            assert project is not None
            assert project.project_version == 1
            assert project.research_topic is None
            assert version_records(session, project_id) == []
    finally:
        engine.dispose()


def test_same_values_are_a_noop_without_touching_version_timestamp_or_audit_history(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-PROFILE-0004"
            repository.create_project(
                project_id=project_id,
                project_name="脱敏项目",
                owner_display_name="测试用户",
                research_topic="不变主题",
                research_constraints=["不变约束"],
            )
            project = session.get(Project, project_id)
            assert project is not None
            original_updated_at = project.updated_at

            result = repository.update_project_profile(
                project_id,
                ProjectProfileUpdate(
                    base_project_version=1,
                    research_topic="不变主题",
                    research_constraints=["不变约束"],
                ),
            )

            assert result.applied is False
            assert result.changed_fields == ()
            assert result.version_record is None
            assert project.project_version == 1
            assert project.updated_at == original_updated_at
            assert version_records(session, project_id) == []
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "payload",
    [
        {"base_project_version": 1},
        {"base_project_version": 1, "research_topic": "   "},
        {"base_project_version": 1, "research_constraints": ["有效约束", " "]},
        {"base_project_version": 1, "research_constraints": ("不是列表",)},
        {"base_project_version": 1, "research_background": None},
    ],
)
def test_profile_schema_rejects_no_update_blank_constraints_and_explicit_null(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ProjectProfileUpdate.model_validate(payload)


def test_profile_update_rolls_back_header_and_version_record_together(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        project_id = "PRJ-PROFILE-ROLLBACK-0001"
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, project_id)
            session.commit()
            repository.update_project_profile(
                project_id, ProjectProfileUpdate(base_project_version=1, research_topic="可回滚主题")
            )
            session.rollback()

        with session_factory() as verification_session:
            project = verification_session.get(Project, project_id)
            assert project is not None
            assert project.project_version == 1
            assert project.research_topic is None
            assert version_records(verification_session, project_id) == []
    finally:
        engine.dispose()


def test_missing_project_and_raw_input_never_create_records(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            update = ProjectProfileUpdate(base_project_version=1, research_topic="脱敏主题")
            with pytest.raises(ProjectNotFoundError):
                repository.update_project_profile("PRJ-PROFILE-NOT-FOUND", update)
            with pytest.raises(TypeError):
                repository.update_project_profile("PRJ-PROFILE-NOT-FOUND", {"research_topic": "x"})  # type: ignore[arg-type]
            assert session.scalar(select(func.count()).select_from(Project)) == 0
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
    finally:
        engine.dispose()
