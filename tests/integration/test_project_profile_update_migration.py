"""Profile-update persistence against a temporary Alembic-migrated SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.project import ProjectProfileUpdate, VersionRecord


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_profile_update_and_audit_record_persist_after_real_migration(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'project_profile_update_integration.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    project_id = "PRJ-PROFILE-INTEGRATION-0001"
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id=project_id,
                project_name="脱敏集成项目",
                owner_display_name="测试用户",
            )
            result = repository.update_project_profile(
                project_id,
                ProjectProfileUpdate(
                    base_project_version=1,
                    research_topic="脱敏集成主题",
                    research_constraints=["仅限脱敏数据"],
                ),
            )
            assert result.applied is True
            session.commit()

        with session_factory() as session:
            project = session.get(Project, project_id)
            records = list(
                session.scalars(
                    select(ProjectObject).where(
                        ProjectObject.project_id == project_id,
                        ProjectObject.object_collection == "version_history",
                    )
                )
            )
            assert project is not None
            assert project.project_version == 2
            assert project.research_topic == "脱敏集成主题"
            assert project.research_constraints_json == ["仅限脱敏数据"]
            assert len(records) == 1
            record = VersionRecord.model_validate(records[0].object_json)
            assert record.change_type == "update_project_profile"
            assert record.changed_object_ids == []
            assert record.project_version == 2
            assert record.previous_project_version == 1
    finally:
        engine.dispose()
