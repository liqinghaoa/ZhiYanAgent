"""Offline tests for single pending-MemoryUpdate confirmation and rejection."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, Project, ProjectObject
from app.persistence.repositories import (
    DuplicateProjectObjectError,
    PendingUpdateDecisionStateError,
    ProjectMemoryRepository,
    ProjectVersionConflictError,
    TargetObjectMismatchError,
    UnsupportedMemoryUpdateError,
)
from app.schemas.common import MemoryUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'pending_update_decisions.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def candidate_update(
    update_id: str,
    innovation_id: str,
    *,
    base_project_version: int = 1,
    operation: str = "append",
    target_collection: str = "candidate_innovations",
    new_value_id: str | None = None,
    id_field: str = "innovation_id",
) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": operation,
            "target_collection": target_collection,
            "target_object_id": innovation_id,
            "base_project_version": base_project_version,
            "new_value": {
                id_field: new_value_id or innovation_id,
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


def create_project(repository: ProjectMemoryRepository, project_id: str) -> None:
    repository.create_project(
        project_id=project_id,
        project_name="脱敏项目",
        owner_display_name="测试用户",
    )


def project_objects(session, project_id: str) -> list[ProjectObject]:
    return list(session.scalars(select(ProjectObject).where(ProjectObject.project_id == project_id)))


def test_confirm_append_writes_formal_object_and_version_record(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-CONFIRM-0001"
            update = candidate_update("UPD-DECISION-CONFIRM-0001", "INN-DECISION-CONFIRM-0001")
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])

            decided = repository.confirm_pending_update(
                project_id, update.update_id, confirmed_by="用户", confirmation_note="同意写入"
            )

            assert decided.processing_status == "confirmed"
            assert decided.processed_by == "用户"
            assert decided.processing_note == "同意写入"
            assert decided.processed_at is not None
            project = session.get(Project, project_id)
            assert project is not None and project.project_version == 2
            objects = project_objects(session, project_id)
            assert len(objects) == 2
            formal_object = next(item for item in objects if item.object_collection == "candidate_innovations")
            assert formal_object.object_id == update.target_object_id
            assert formal_object.object_type == "CandidateInnovation"
            assert formal_object.object_version == 1
            assert formal_object.object_status == "user_confirmed"
            assert formal_object.confirmation_status == "user_confirmed"
            assert formal_object.object_json["object_status"] == "user_confirmed"
            assert formal_object.object_json["confirmation_status"] == "user_confirmed"
            version_record = next(item for item in objects if item.object_collection == "version_history")
            assert version_record.object_type == "VersionRecord"
            assert re.fullmatch(r"VER-\d{8}-\d{6}-[A-F0-9]{6}", version_record.object_id)
            assert version_record.object_json["previous_project_version"] == 1
            assert version_record.object_json["project_version"] == 2
            assert version_record.object_json["changed_object_ids"] == [update.target_object_id]
            assert version_record.object_json["changed_by"] == "AG00_Zhiyan_Main"
            assert version_record.object_json["source_agent"] == update.source_agent
            assert version_record.object_json["confirmation_status"] == "user_confirmed"
    finally:
        engine.dispose()


def test_confirm_same_version_batch_writes_all_objects_and_one_version_record(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-BATCH-0001"
            updates = [
                candidate_update("UPD-DECISION-BATCH-HYP", "HYP-DECISION-BATCH-0001", target_collection="hypotheses", id_field="hypothesis_id"),
                candidate_update("UPD-DECISION-BATCH-PLAN", "PLAN-DECISION-BATCH-0001", target_collection="experiment_plans", id_field="experiment_plan_id"),
                candidate_update("UPD-DECISION-BATCH-MET", "MET-DECISION-BATCH-0001", target_collection="evaluation_metrics", id_field="metric_id"),
            ]
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, updates)

            decided = repository.confirm_pending_updates(
                project_id,
                [update.update_id for update in updates],
                confirmed_by="用户",
                confirmation_note="确认同一份实验设计",
            )

            assert [record.processing_status for record in decided] == ["confirmed", "confirmed", "confirmed"]
            project = session.get(Project, project_id)
            assert project is not None and project.project_version == 2
            objects = project_objects(session, project_id)
            formal = [item for item in objects if item.object_collection != "version_history"]
            assert {item.object_id for item in formal} == {update.target_object_id for update in updates}
            assert all(item.confirmation_status == "user_confirmed" for item in formal)
            version_records = [item for item in objects if item.object_collection == "version_history"]
            assert len(version_records) == 1
            assert version_records[0].object_json["change_type"] == "append_batch"
            assert version_records[0].object_json["changed_object_ids"] == [
                update.target_object_id for update in updates
            ]
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("collection", "id_field", "object_id", "object_type"),
    [
        ("hypotheses", "hypothesis_id", "HYP-DECISION-0001", "ResearchHypothesis"),
        ("experiment_plans", "experiment_plan_id", "PLAN-DECISION-0001", "ExperimentPlan"),
        ("evaluation_metrics", "metric_id", "MET-DECISION-0001", "EvaluationMetric"),
        ("results", "result_id", "RES-DECISION-0001", "Result"),
        ("conclusions", "conclusion_id", "CON-DECISION-0001", "Conclusion"),
        ("academic_materials", "academic_material_id", "MAT-DECISION-0001", "AcademicMaterial"),
    ],
)
def test_specialist_agent_updates_remain_pending_until_confirmed_then_write(
    tmp_path: Path,
    collection: str,
    id_field: str,
    object_id: str,
    object_type: str,
) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-SPECIALIST-0001"
            update = candidate_update(
                f"UPD-DECISION-{collection}",
                object_id,
                target_collection=collection,
                id_field=id_field,
            )
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])

            assert project_objects(session, project_id) == []
            decided = repository.confirm_pending_update(project_id, update.update_id, confirmed_by="用户")

            assert decided.processing_status == "confirmed"
            formal_object = next(
                item for item in project_objects(session, project_id) if item.object_collection == collection
            )
            assert formal_object.object_id == object_id
            assert formal_object.object_type == object_type
            assert formal_object.object_json[id_field] == object_id
    finally:
        engine.dispose()


def test_reject_keeps_project_version_and_formal_objects_unchanged(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-REJECT-0001"
            update = candidate_update("UPD-DECISION-REJECT-0001", "INN-DECISION-REJECT-0001")
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])

            decided = repository.reject_pending_update(
                project_id, update.update_id, rejected_by="用户", rejection_note="暂不采纳"
            )

            assert decided.processing_status == "rejected"
            assert decided.processed_by == "用户"
            assert decided.processing_note == "暂不采纳"
            assert session.get(Project, project_id).project_version == 1  # type: ignore[union-attr]
            assert project_objects(session, project_id) == []
    finally:
        engine.dispose()


def test_version_conflict_leaves_pending_update_and_formal_state_unchanged(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-CONFLICT-0001"
            update = candidate_update("UPD-DECISION-CONFLICT-0001", "INN-DECISION-CONFLICT-0001")
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])
            pending = session.get(PendingUpdate, update.update_id)
            assert pending is not None
            pending.base_project_version = 2
            pending.memory_update_json = {**pending.memory_update_json, "base_project_version": 2}
            session.flush()

            with pytest.raises(ProjectVersionConflictError):
                repository.confirm_pending_update(project_id, update.update_id, confirmed_by="用户")

            assert pending.processing_status == "pending"
            assert session.get(Project, project_id).project_version == 1  # type: ignore[union-attr]
            assert project_objects(session, project_id) == []
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("operation", "collection"),
    [("update", "candidate_innovations"), ("append", "evidence_graph")],
)
def test_unsupported_operation_or_collection_remains_pending(
    tmp_path: Path, operation: str, collection: str
) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-UNSUPPORTED-0001"
            update = candidate_update(
                f"UPD-DECISION-UNSUPPORTED-{operation}-{collection}",
                "INN-DECISION-UNSUPPORTED-0001",
                operation=operation,
                target_collection=collection,
            )
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])

            with pytest.raises(UnsupportedMemoryUpdateError):
                repository.confirm_pending_update(project_id, update.update_id, confirmed_by="用户")

            assert session.get(PendingUpdate, update.update_id).processing_status == "pending"  # type: ignore[union-attr]
            assert project_objects(session, project_id) == []
    finally:
        engine.dispose()


def test_target_id_mismatch_or_existing_object_never_overwrites(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-DUPLICATE-0001"
            mismatch = candidate_update(
                "UPD-DECISION-MISMATCH-0001",
                "INN-DECISION-MISMATCH-0001",
                new_value_id="INN-DECISION-DIFFERENT-0001",
            )
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [mismatch])
            with pytest.raises(TargetObjectMismatchError):
                repository.confirm_pending_update(project_id, mismatch.update_id, confirmed_by="用户")
            assert session.get(PendingUpdate, mismatch.update_id).processing_status == "pending"  # type: ignore[union-attr]

            first = candidate_update("UPD-DECISION-FIRST-0001", "INN-DECISION-DUPLICATE-0001")
            repository.stage_memory_updates(project_id, [first])
            repository.confirm_pending_update(project_id, first.update_id, confirmed_by="用户")
            duplicate = candidate_update(
                "UPD-DECISION-DUPLICATE-0001",
                "INN-DECISION-DUPLICATE-0001",
                base_project_version=2,
            )
            repository.stage_memory_updates(project_id, [duplicate])
            with pytest.raises(DuplicateProjectObjectError):
                repository.confirm_pending_update(project_id, duplicate.update_id, confirmed_by="用户")

            assert session.get(PendingUpdate, duplicate.update_id).processing_status == "pending"  # type: ignore[union-attr]
            assert len(project_objects(session, project_id)) == 2
    finally:
        engine.dispose()


def test_decided_updates_cannot_be_processed_again(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_id = "PRJ-DECISION-SECOND-0001"
            confirmed = candidate_update("UPD-DECISION-SECOND-CONFIRM", "INN-DECISION-SECOND-CONFIRM")
            rejected = candidate_update("UPD-DECISION-SECOND-REJECT", "INN-DECISION-SECOND-REJECT")
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [confirmed, rejected])
            repository.confirm_pending_update(project_id, confirmed.update_id, confirmed_by="用户")
            # The other proposal was made against version 1, but rejection does not require a version match.
            repository.reject_pending_update(project_id, rejected.update_id, rejected_by="用户")

            with pytest.raises(PendingUpdateDecisionStateError):
                repository.reject_pending_update(project_id, confirmed.update_id, rejected_by="用户")
            with pytest.raises(PendingUpdateDecisionStateError):
                repository.confirm_pending_update(project_id, rejected.update_id, confirmed_by="用户")
    finally:
        engine.dispose()


def test_explicit_rollback_reverts_every_confirmation_change(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        project_id = "PRJ-DECISION-ROLLBACK-0001"
        update = candidate_update("UPD-DECISION-ROLLBACK-0001", "INN-DECISION-ROLLBACK-0001")
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            create_project(repository, project_id)
            repository.stage_memory_updates(project_id, [update])
            session.commit()

            repository.confirm_pending_update(project_id, update.update_id, confirmed_by="用户")
            session.rollback()

        with session_factory() as verification_session:
            pending = verification_session.get(PendingUpdate, update.update_id)
            project = verification_session.get(Project, project_id)
            assert pending is not None and pending.processing_status == "pending"
            assert project is not None and project.project_version == 1
            assert project_objects(verification_session, project_id) == []
    finally:
        engine.dispose()
