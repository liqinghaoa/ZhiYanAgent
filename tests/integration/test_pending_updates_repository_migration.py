"""Pending-update staging against a temporary Alembic-migrated SQLite database."""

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


def test_staged_update_persists_in_the_migrated_pending_table_only(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'pending_updates_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")

    update = MemoryUpdate.model_validate(
        {
            "update_id": "UPD-INTEGRATION-0001",
            "operation": "append",
            "target_collection": "candidate_innovations",
            "target_object_id": "INN-INTEGRATION-0001",
            "base_project_version": 1,
            "new_value": {},
            "reason": "脱敏集成暂存建议",
            "source_agent": "AG01_ResearchInsight",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": "2026-07-11T10:00:00+00:00",
        }
    )
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id="PRJ-PENDING-INTEGRATION-0001",
                project_name="脱敏集成项目",
                owner_display_name="测试用户",
            )
            repository.stage_memory_updates("PRJ-PENDING-INTEGRATION-0001", [update])
            session.commit()

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            staged = repository.get_pending_update("PRJ-PENDING-INTEGRATION-0001", update.update_id)
            project = session.get(Project, "PRJ-PENDING-INTEGRATION-0001")

            assert staged is not None
            assert staged.processing_status == "pending"
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 1
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
            assert project is not None and project.project_version == 1
    finally:
        engine.dispose()
