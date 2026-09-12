"""Pending-update decisions against a temporary Alembic-migrated SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.common import MemoryUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def memory_update(update_id: str, innovation_id: str, base_project_version: int) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": "append",
            "target_collection": "candidate_innovations",
            "target_object_id": innovation_id,
            "base_project_version": base_project_version,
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


def test_confirm_and_reject_persist_consistently_after_real_migration(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'pending_update_decisions_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    project_id = "PRJ-DECISION-INTEGRATION-0001"
    confirmed_update = memory_update(
        "UPD-DECISION-INTEGRATION-CONFIRM", "INN-DECISION-INTEGRATION-CONFIRM", 1
    )
    rejected_update = memory_update(
        "UPD-DECISION-INTEGRATION-REJECT", "INN-DECISION-INTEGRATION-REJECT", 2
    )
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id=project_id,
                project_name="脱敏集成项目",
                owner_display_name="测试用户",
            )
            repository.stage_memory_updates(project_id, [confirmed_update])
            repository.confirm_pending_update(project_id, confirmed_update.update_id, confirmed_by="用户")
            session.commit()

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.stage_memory_updates(project_id, [rejected_update])
            repository.reject_pending_update(project_id, rejected_update.update_id, rejected_by="用户")
            session.commit()

        with session_factory() as session:
            project = session.get(Project, project_id)
            confirmed = session.get(PendingUpdate, confirmed_update.update_id)
            rejected = session.get(PendingUpdate, rejected_update.update_id)
            formal_objects = list(
                session.scalars(select(ProjectObject).where(ProjectObject.project_id == project_id))
            )
            assert project is not None and project.project_version == 2
            assert confirmed is not None and confirmed.processing_status == "confirmed"
            assert rejected is not None and rejected.processing_status == "rejected"
            assert len(formal_objects) == 2
            assert {item.object_collection for item in formal_objects} == {
                "candidate_innovations",
                "version_history",
            }
            assert session.scalar(
                select(func.count()).select_from(ProjectObject).where(ProjectObject.project_id == project_id)
            ) == 2
    finally:
        engine.dispose()
