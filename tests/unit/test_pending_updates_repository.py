"""Offline tests for validated MemoryUpdate staging only."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, Project, ProjectObject
from app.persistence.repositories import (
    DuplicatePendingUpdateError,
    ProjectMemoryRepository,
    ProjectNotFoundError,
    ProjectVersionConflictError,
)
from app.schemas.common import MemoryUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'pending_updates_repository.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def memory_update(
    update_id: str,
    *,
    base_project_version: int = 1,
    created_at: str = "2026-07-11T10:00:00+00:00",
    requires_confirmation: bool = True,
) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": "append",
            "target_collection": "candidate_innovations",
            "target_object_id": "INN-TEST-0001",
            "base_project_version": base_project_version,
            "new_value": {},
            "reason": "脱敏测试建议",
            "source_agent": "AG01_ResearchInsight",
            "requires_confirmation": requires_confirmation,
            "confirmation_status": "pending_user",
            "created_at": created_at,
        }
    )


def create_project(repository: ProjectMemoryRepository, project_id: str) -> None:
    repository.create_project(project_id=project_id, project_name="脱敏项目", owner_display_name="测试用户")


def test_stage_one_validated_update_preserves_json_and_never_writes_project_objects(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, "PRJ-PENDING-0001")
            update = memory_update("UPD-PENDING-0001", requires_confirmation=False)

            staged = repository.stage_memory_updates(
                "PRJ-PENDING-0001", [update], request_id="REQ-PENDING-0001", trace_id="TRC-PENDING-0001"
            )

            assert len(staged) == 1
            assert staged[0].update_id == update.update_id
            assert staged[0].base_project_version == 1
            assert staged[0].source_agent == "AG01_ResearchInsight"
            assert staged[0].memory_update == update
            assert staged[0].created_at == update.created_at
            assert staged[0].processing_status == "pending"
            assert staged[0].processed_at is None
            assert staged[0].processed_by is None
            assert staged[0].processing_note is None
            record = session.get(PendingUpdate, update.update_id)
            project = session.get(Project, "PRJ-PENDING-0001")
            assert record is not None
            assert record.request_id == "REQ-PENDING-0001"
            assert record.trace_id == "TRC-PENDING-0001"
            assert record.memory_update_json == update.model_dump(mode="json")
            assert project is not None and project.project_version == 1
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
    finally:
        engine.dispose()


def test_batch_staging_succeeds_and_list_is_stably_sorted(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, "PRJ-PENDING-0002")
            update_b = memory_update("UPD-PENDING-B")
            update_a = memory_update("UPD-PENDING-A")

            repository.stage_memory_updates("PRJ-PENDING-0002", [update_b, update_a])

            assert [record.update_id for record in repository.list_pending_updates("PRJ-PENDING-0002")] == [
                "UPD-PENDING-A",
                "UPD-PENDING-B",
            ]
    finally:
        engine.dispose()


def test_version_mismatch_rejects_the_entire_batch_before_any_pending_row_is_added(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, "PRJ-PENDING-0003")

            with pytest.raises(ProjectVersionConflictError):
                repository.stage_memory_updates(
                    "PRJ-PENDING-0003",
                    [memory_update("UPD-PENDING-VALID"), memory_update("UPD-PENDING-STALE", base_project_version=2)],
                )

            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
    finally:
        engine.dispose()


def test_missing_project_and_unvalidated_raw_input_do_not_write_records(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            with pytest.raises(ProjectNotFoundError):
                repository.stage_memory_updates("PRJ-NOT-FOUND", [memory_update("UPD-PENDING-0004")])

            create_project(repository, "PRJ-PENDING-0004")
            with pytest.raises(TypeError):
                repository.stage_memory_updates("PRJ-PENDING-0004", [{}])  # type: ignore[list-item]

            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
    finally:
        engine.dispose()


def test_duplicate_update_id_never_overwrites_or_creates_a_second_record(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, "PRJ-PENDING-0005")
            update = memory_update("UPD-PENDING-DUPLICATE")
            repository.stage_memory_updates("PRJ-PENDING-0005", [update])
            session.commit()

            with pytest.raises(DuplicatePendingUpdateError):
                repository.stage_memory_updates("PRJ-PENDING-0005", [update])
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 1
    finally:
        engine.dispose()


def test_pending_queries_are_project_scoped_and_staging_does_not_commit(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, "PRJ-PENDING-0006")
            create_project(repository, "PRJ-PENDING-0007")
            repository.stage_memory_updates("PRJ-PENDING-0006", [memory_update("UPD-PENDING-SCOPED")])
            repository.stage_memory_updates("PRJ-PENDING-0007", [memory_update("UPD-PENDING-OTHER")])
            session.commit()

            assert [record.update_id for record in repository.list_pending_updates("PRJ-PENDING-0006")] == [
                "UPD-PENDING-SCOPED"
            ]
            assert repository.get_pending_update("PRJ-PENDING-0006", "UPD-PENDING-OTHER") is None
            assert repository.get_pending_update("PRJ-PENDING-0006", "UPD-PENDING-SCOPED") is not None

            repository.stage_memory_updates("PRJ-PENDING-0006", [memory_update("UPD-PENDING-ROLLBACK")])
            session.rollback()

        with session_factory() as verification_session:
            records = ProjectMemoryRepository(verification_session).list_pending_updates("PRJ-PENDING-0006")
            assert [record.update_id for record in records] == ["UPD-PENDING-SCOPED"]
    finally:
        engine.dispose()
