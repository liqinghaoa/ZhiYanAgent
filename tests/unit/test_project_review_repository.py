"""Offline read-only formal-object and project-review tests for the P2 lifecycle."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.common import MemoryUpdate
from app.schemas.project import VersionRecord


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'project_review_repository.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def memory_update(update_id: str, innovation_id: str) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": "append",
            "target_collection": "candidate_innovations",
            "target_object_id": innovation_id,
            "base_project_version": 1,
            "new_value": {
                "innovation_id": innovation_id,
                "title": "脱敏候选创新",
                "content_nature": "agent_suggestion",
                "object_status": "proposed",
                "confirmation_status": "pending_user",
                "created_at": "2026-07-11T10:00:00+00:00",
            },
            "reason": "脱敏测试建议",
            "source_agent": "AG01_ResearchInsight",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": "2026-07-11T10:00:00+00:00",
        }
    )


def create_completed_project(repository: ProjectMemoryRepository, project_id: str) -> tuple[MemoryUpdate, MemoryUpdate]:
    confirmed = memory_update("UPD-REVIEW-CONFIRM-0001", "INN-REVIEW-CONFIRM-0001")
    rejected = memory_update("UPD-REVIEW-REJECT-0001", "INN-REVIEW-REJECT-0001")
    repository.create_project(
        project_id=project_id,
        project_name="脱敏回顾项目",
        owner_display_name="测试用户",
        research_topic="脱敏研究主题",
    )
    repository.stage_memory_updates(project_id, [confirmed, rejected])
    repository.confirm_pending_update(project_id, confirmed.update_id, confirmed_by="用户")
    repository.reject_pending_update(project_id, rejected.update_id, rejected_by="用户")
    return confirmed, rejected


def persisted_state(session, project_id: str) -> dict[str, object]:
    project = session.get(Project, project_id)
    objects = list(
        session.scalars(
            select(ProjectObject)
            .where(ProjectObject.project_id == project_id)
            .order_by(ProjectObject.object_id.asc())
        )
    )
    pending_updates = list(
        session.scalars(
            select(PendingUpdate)
            .where(PendingUpdate.project_id == project_id)
            .order_by(PendingUpdate.update_id.asc())
        )
    )
    assert project is not None
    return {
        "project_version": project.project_version,
        "project_updated_at": project.updated_at.isoformat(),
        "objects": [
            {
                "object_id": row.object_id,
                "collection": row.object_collection,
                "status": row.object_status,
                "confirmation": row.confirmation_status,
                "object_json": deepcopy(row.object_json),
            }
            for row in objects
        ],
        "pending_updates": [
            {
                "update_id": row.update_id,
                "processing_status": row.processing_status,
                "processed_by": row.processed_by,
                "processing_note": row.processing_note,
            }
            for row in pending_updates
        ],
    }


def test_project_review_closes_the_p2_lifecycle_with_factual_counts(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-REVIEW-0001"
            confirmed, rejected = create_completed_project(repository, project_id)
            session.commit()

            objects = repository.get_objects(project_id)
            review = repository.get_project_review(project_id)

            assert objects is not None and len(objects) == 1
            assert objects[0].object_id == confirmed.target_object_id
            assert objects[0].object_collection == "candidate_innovations"
            assert objects[0].object_status == "user_confirmed"
            assert objects[0].confirmation_status == "user_confirmed"
            assert objects[0].object_json["innovation_id"] == confirmed.target_object_id
            assert rejected.target_object_id not in {item.object_id for item in objects}
            assert review is not None
            assert review.project_version == 2
            assert review.project_stage == "new"
            assert review.project_status == "active"
            assert review.project_name == "脱敏回顾项目"
            assert review.research_topic == "脱敏研究主题"
            assert review.formal_object_count == 1
            assert review.object_counts_by_collection == {"candidate_innovations": 1}
            assert review.object_counts_by_object_status == {"user_confirmed": 1}
            assert review.object_counts_by_confirmation_status == {"user_confirmed": 1}
            assert review.pending_update_count == 0
            assert review.latest_version_record is not None
            assert review.latest_version_record.project_version == 2
            assert review.latest_version_record.previous_project_version == 1
            assert review.latest_version_record.changed_object_ids == [confirmed.target_object_id]
            assert review.latest_version_record.source_agent == "AG01_ResearchInsight"
    finally:
        engine.dispose()


def test_object_filters_version_history_and_read_only_calls_do_not_mutate_rows(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-REVIEW-0002"
            confirmed, _ = create_completed_project(repository, project_id)
            session.commit()
            before = persisted_state(session, project_id)

            default_objects = repository.get_objects(project_id)
            all_objects = repository.get_objects(project_id, include_version_history=True)
            collection_matches = repository.get_objects(project_id, object_collection="candidate_innovations")
            status_matches = repository.get_objects(project_id, object_status="user_confirmed")
            confirmation_matches = repository.get_objects(project_id, confirmation_status="user_confirmed")
            no_matches = repository.get_objects(project_id, object_status="proposed")
            assert default_objects is not None and len(default_objects) == 1
            assert all_objects is not None and len(all_objects) == 2
            assert any(item.object_collection == "version_history" for item in all_objects)
            assert collection_matches is not None and [item.object_id for item in collection_matches] == [
                confirmed.target_object_id
            ]
            assert status_matches is not None and len(status_matches) == 1
            assert confirmation_matches is not None and len(confirmation_matches) == 1
            assert no_matches == []
            default_objects[0].object_json["title"] = "不应写回"
            assert repository.get_project_review(project_id) is not None

            assert persisted_state(session, project_id) == before
            assert not session.dirty
    finally:
        engine.dispose()


def test_missing_project_returns_none_for_both_read_only_methods(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            assert repository.get_objects("PRJ-REVIEW-NOT-FOUND") is None
            assert repository.get_project_review("PRJ-REVIEW-NOT-FOUND") is None
    finally:
        engine.dispose()


def test_read_only_methods_do_not_autoflush_caller_changes(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        project_id = "PRJ-REVIEW-NOAUTOFLUSH-0001"
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_completed_project(repository, project_id)
            session.commit()
            project = session.get(Project, project_id)
            assert project is not None
            project.project_name = "仅限调用方内存的变更"

            assert repository.get_objects(project_id) is not None
            assert repository.get_project_review(project_id) is not None
            assert project in session.dirty

            with session_factory() as verification_session:
                persisted_project = verification_session.get(Project, project_id)
                assert persisted_project is not None
                assert persisted_project.project_name == "脱敏回顾项目"
            session.rollback()
    finally:
        engine.dispose()


def test_version_record_schema_requires_contract_fields_and_ver_prefix() -> None:
    record = VersionRecord.model_validate(
        {
            "version_record_id": "VER-REVIEW-0001",
            "project_version": 2,
            "previous_project_version": 1,
            "change_type": "append_candidate_innovations",
            "changed_object_ids": ["INN-REVIEW-0001"],
            "change_summary": "经用户确认写入正式项目对象",
            "change_reason": "专业 Agent 输出，经用户确认写入",
            "changed_by": "AG00_Zhiyan_Main",
            "source_agent": "AG01_ResearchInsight",
            "confirmation_status": "user_confirmed",
            "created_at": "2026-07-11T10:00:00+00:00",
        }
    )

    assert record.version_record_id == "VER-REVIEW-0001"
    with pytest.raises(ValidationError):
        VersionRecord.model_validate({**record.model_dump(mode="json"), "version_record_id": "BAD-0001"})
