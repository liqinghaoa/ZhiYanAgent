"""P2 lifecycle read-back against a temporary Alembic-migrated SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.common import MemoryUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def update(update_id: str, innovation_id: str) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": "append",
            "target_collection": "candidate_innovations",
            "target_object_id": innovation_id,
            "base_project_version": 1,
            "new_value": {
                "innovation_id": innovation_id,
                "title": "脱敏集成候选创新",
                "content_nature": "agent_suggestion",
                "object_status": "proposed",
                "confirmation_status": "pending_user",
                "created_at": "2026-07-11T10:00:00+00:00",
            },
            "reason": "脱敏集成建议",
            "source_agent": "AG01_ResearchInsight",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": "2026-07-11T10:00:00+00:00",
        }
    )


def test_p2_lifecycle_review_reads_only_migrated_persistence_state(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'project_review_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    project_id = "PRJ-REVIEW-INTEGRATION-0001"
    confirmed = update("UPD-REVIEW-INTEGRATION-CONFIRM", "INN-REVIEW-INTEGRATION-CONFIRM")
    rejected = update("UPD-REVIEW-INTEGRATION-REJECT", "INN-REVIEW-INTEGRATION-REJECT")
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id=project_id,
                project_name="脱敏集成回顾项目",
                owner_display_name="测试用户",
            )
            repository.stage_memory_updates(project_id, [confirmed, rejected])
            repository.confirm_pending_update(project_id, confirmed.update_id, confirmed_by="用户")
            repository.reject_pending_update(project_id, rejected.update_id, rejected_by="用户")
            session.commit()

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            objects = repository.get_objects(project_id)
            review = repository.get_project_review(project_id)

            assert objects is not None and [item.object_id for item in objects] == [confirmed.target_object_id]
            assert review is not None
            assert review.project_version == 2
            assert review.formal_object_count == 1
            assert review.pending_update_count == 0
            assert review.latest_version_record is not None
            assert review.latest_version_record.changed_object_ids == [confirmed.target_object_id]
    finally:
        engine.dispose()
