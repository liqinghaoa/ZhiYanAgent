"""Offline tests for AG00 project/session context resolution only."""

from __future__ import annotations

import inspect
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject, SessionState
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.entry import Ag00UserInput
from app.services import context_resolution as resolution_module
from app.services.context_resolution import resolve_project_context


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'context_resolution.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def entry_input(session_id: str, project_id: str | None = None) -> Ag00UserInput:
    return Ag00UserInput(
        user_query="脱敏入口请求",
        project_id=project_id,
        session_id=session_id,
    )


def test_new_project_is_empty_bound_to_session_and_returns_context_and_snapshot(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            result = resolve_project_context(entry_input("SESSION-CONTEXT-NEW"), repository)

            assert result.resolution_status.value == "ready"
            assert result.resolution_source.value == "new_project"
            assert result.errors == []
            assert result.project_context is not None
            assert result.context_snapshot is not None
            context = result.project_context
            snapshot = result.context_snapshot
            assert context.project_version == 1
            assert context.project_stage.value == "new"
            assert context.project_status == "active"
            assert context.research_topic is None
            assert context.research_background is None
            assert context.research_objective is None
            assert snapshot.project_id == context.project_id
            assert snapshot.project_version == 1
            assert snapshot.research_topic is None
            assert snapshot.research_background_summary is None
            assert snapshot.selected_object_refs.model_dump() == {
                "research_question_ids": [],
                "innovation_ids": [],
                "hypothesis_ids": [],
                "experiment_plan_ids": [],
                "metric_ids": [],
                "result_ids": [],
            }
            assert snapshot.relevant_objects == {}
            assert snapshot.pending_confirmations == []
            session_state = session.get(SessionState, "SESSION-CONTEXT-NEW")
            assert session_state is not None
            assert session_state.project_id == context.project_id
            assert session_state.state_json == {}
            assert "脱敏入口请求" not in str(session_state.state_json)
    finally:
        engine.dispose()


def test_session_restore_reuses_existing_project_without_creating_another(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            first = resolve_project_context(entry_input("SESSION-CONTEXT-RESTORE"), repository)
            assert first.project_context is not None
            first_project_id = first.project_context.project_id
            session.commit()

            restored = resolve_project_context(entry_input("SESSION-CONTEXT-RESTORE"), repository)
            assert restored.resolution_source.value == "session_restore"
            assert restored.project_context is not None
            assert restored.project_context.project_id == first_project_id
            assert session.scalar(select(func.count()).select_from(Project)) == 1
    finally:
        engine.dispose()


def test_explicit_project_has_priority_and_preserves_session_state_json(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            initial = resolve_project_context(entry_input("SESSION-CONTEXT-EXPLICIT"), repository)
            assert initial.project_context is not None
            explicit = repository.create_project(
                project_id="PRJ-CONTEXT-EXPLICIT-0001",
                project_name="显式项目",
                owner_display_name="测试用户",
            )
            session_state = session.get(SessionState, "SESSION-CONTEXT-EXPLICIT")
            assert session_state is not None
            session_state.state_json = {"safe_internal_marker": "preserved"}
            session.commit()

            result = resolve_project_context(
                entry_input("SESSION-CONTEXT-EXPLICIT", explicit.project_id), repository
            )

            assert result.resolution_source.value == "explicit_project"
            assert result.project_context is not None
            assert result.project_context.project_id == explicit.project_id
            assert session_state.project_id == explicit.project_id
            assert session_state.state_json == {"safe_internal_marker": "preserved"}
            assert session_state.project_id != initial.project_context.project_id
    finally:
        engine.dispose()


def test_missing_explicit_project_returns_e200_without_creating_or_rebinding(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            initial = resolve_project_context(entry_input("SESSION-CONTEXT-MISSING"), repository)
            assert initial.project_context is not None
            session.commit()
            original_project_id = initial.project_context.project_id
            project_count_before = session.scalar(select(func.count()).select_from(Project))

            result = resolve_project_context(
                entry_input("SESSION-CONTEXT-MISSING", "PRJ-CONTEXT-NOT-FOUND"), repository
            )

            assert result.resolution_status.value == "failed"
            assert result.resolution_source.value == "explicit_project"
            assert result.project_context is None
            assert result.context_snapshot is None
            assert result.errors[0].error_code.value == "E200_PROJECT_NOT_FOUND"
            assert session.scalar(select(func.count()).select_from(Project)) == project_count_before
            assert repository.get_session_project_id("SESSION-CONTEXT-MISSING") == original_project_id
    finally:
        engine.dispose()


def test_context_resolution_rolls_back_new_project_and_session_binding_together(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        session_id = "SESSION-CONTEXT-ROLLBACK"
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            result = resolve_project_context(entry_input(session_id), repository)
            assert result.project_context is not None
            project_id = result.project_context.project_id
            session.rollback()

        with session_factory() as verification_session:
            repository = ProjectMemoryRepository(verification_session)
            assert repository.get_project_context(project_id) is None
            assert repository.get_session_project_id(session_id) is None
    finally:
        engine.dispose()


def test_service_does_not_import_router_config_or_network_and_other_tables_remain_empty(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        module_source = inspect.getsource(resolution_module)
        assert "app.services.router" not in module_source
        assert "app.core.config" not in module_source
        assert "httpx" not in module_source
        assert "requests" not in module_source
        assert "AG01" not in module_source

        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            result = resolve_project_context(entry_input("SESSION-CONTEXT-EMPTY-TABLES"), repository)
            assert result.project_context is not None
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
            assert session.scalar(select(func.count()).select_from(AgentTrace)) == 0
    finally:
        engine.dispose()
