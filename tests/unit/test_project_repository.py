"""Offline tests for the minimal projects-table ProjectMemory repository."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.ids import generate_project_id
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, ProjectObject, SessionState
from app.persistence.repositories import InvalidContextSelectionError, ProjectMemoryRepository


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrated_session_factory(tmp_path: Path):
    database_url = f"sqlite:///{(tmp_path / 'project_repository.db').as_posix()}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    return engine, create_session_factory(engine)


def test_generate_project_id_has_the_contract_prefix_and_format() -> None:
    project_id = generate_project_id()

    assert re.fullmatch(r"PRJ-\d{8}-\d{6}-[0-9A-F]{6}", project_id)


def test_create_project_returns_complete_context_and_round_trips_metadata(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            context = repository.create_project(
                project_id="PRJ-REPOSITORY-0001",
                project_name="脱敏项目",
                owner_display_name="测试用户",
                research_domain=["computer_vision", "medical_image_analysis"],
                research_topic="脱敏研究主题",
                research_background="脱敏研究背景",
                research_objective="脱敏研究目标",
                research_constraints=["仅使用公开数据"],
                privacy={
                    "contains_sensitive_data": False,
                    "deidentification_confirmed": True,
                    "blocked_fields": [],
                },
            )

            assert context.project_version == 1
            assert context.project_stage.value == "new"
            assert context.project_status == "active"
            assert context.research_domain == ["computer_vision", "medical_image_analysis"]
            assert context.research_topic == "脱敏研究主题"
            assert context.research_background == "脱敏研究背景"
            assert context.research_constraints == ["仅使用公开数据"]
            assert context.input_files == []
            assert context.evidence_graph.model_dump() == {"nodes": [], "edges": []}
            assert context.privacy.model_dump() == {
                "contains_sensitive_data": False,
                "deidentification_confirmed": True,
                "blocked_fields": [],
            }
            assert all(
                not getattr(context, field_name)
                for field_name in (
                    "sources",
                    "evidence",
                    "claims",
                    "research_questions",
                    "candidate_innovations",
                    "hypotheses",
                    "experiment_plans",
                    "evaluation_metrics",
                    "results",
                    "conclusions",
                    "academic_materials",
                    "advisor_feedback",
                    "decision_records",
                    "version_history",
                )
            )
    finally:
        engine.dispose()


def test_unknown_initial_research_information_remains_null(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            context = ProjectMemoryRepository(session).create_project(
                project_id="PRJ-REPOSITORY-0002",
                project_name="空信息项目",
                owner_display_name="测试用户",
            )

            assert context.research_topic is None
            assert context.research_background is None
            assert context.research_objective is None
    finally:
        engine.dispose()


def test_summary_and_snapshot_are_safe_and_contain_only_current_empty_references(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id="PRJ-REPOSITORY-0003",
                project_name="摘要项目",
                owner_display_name="测试用户",
                research_topic="安全主题",
                research_background="安全背景",
                research_constraints=["约束一"],
            )

            summary = repository.get_project_summary("PRJ-REPOSITORY-0003")
            snapshot = repository.get_context_snapshot("PRJ-REPOSITORY-0003")

            assert summary is not None
            assert set(summary) == {
                "project_id",
                "project_version",
                "project_stage",
                "project_status",
                "project_name",
                "research_topic",
                "updated_at",
            }
            assert "database_url" not in summary
            assert snapshot is not None
            assert snapshot.model_dump(mode="json") == {
                "project_id": "PRJ-REPOSITORY-0003",
                "project_version": 1,
                "project_stage": "new",
                "research_topic": "安全主题",
                "research_background_summary": "安全背景",
                "selected_object_refs": {
                    "research_question_ids": [],
                        "innovation_ids": [],
                        "hypothesis_ids": [],
                        "experiment_plan_ids": [],
                        "metric_ids": [],
                        "result_ids": [],
                },
                "relevant_objects": {},
                "known_constraints": ["约束一"],
                "pending_confirmations": [],
            }
    finally:
        engine.dispose()


def test_execution_context_includes_only_selected_confirmed_object_bodies(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.create_project(
                project_id="PRJ-EXECUTION-CONTEXT-001",
                project_name="执行上下文项目",
                owner_display_name="测试用户",
            )
            session.add_all([
                ProjectObject(
                    object_id="RQ-EXEC-001",
                    project_id="PRJ-EXECUTION-CONTEXT-001",
                    object_collection="research_questions",
                    object_type="ResearchQuestion",
                    object_status="user_confirmed",
                    confirmation_status="user_confirmed",
                    content_nature="user_input",
                    source_agent="AG01_ResearchInsight",
                    object_json={
                        "research_question_id": "RQ-EXEC-001",
                        "question": "正文哨兵必须进入实际执行请求。",
                        "evidence_ids": ["EVD-EXEC-001"],
                    },
                ),
                ProjectObject(
                    object_id="RQ-PROPOSED-001",
                    project_id="PRJ-EXECUTION-CONTEXT-001",
                    object_collection="research_questions",
                    object_type="ResearchQuestion",
                    object_status="proposed",
                    confirmation_status="pending_user",
                    content_nature="agent_suggestion",
                    source_agent="AG01_ResearchInsight",
                    object_json={"question": "不得进入执行上下文。"},
                ),
            ])
            session.flush()

            snapshot = repository.get_context_snapshot("PRJ-EXECUTION-CONTEXT-001", ["RQ-EXEC-001"])
            execution = repository.get_agent_execution_context("PRJ-EXECUTION-CONTEXT-001", ["RQ-EXEC-001"])

            assert snapshot is not None
            assert "question" not in snapshot.relevant_objects["research_questions"][0]
            assert execution is not None
            assert execution.source_object_ids == ["RQ-EXEC-001"]
            assert execution.evidence_ids == ["EVD-EXEC-001"]
            assert execution.relevant_objects["research_questions"][0]["question"] == "正文哨兵必须进入实际执行请求。"
            with pytest.raises(InvalidContextSelectionError):
                repository.get_agent_execution_context("PRJ-EXECUTION-CONTEXT-001", ["RQ-PROPOSED-001"])
    finally:
        engine.dispose()


def test_missing_project_returns_none_and_duplicate_id_never_overwrites(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            assert repository.get_project_context("PRJ-NOT-FOUND") is None
            assert repository.get_project_summary("PRJ-NOT-FOUND") is None
            assert repository.get_context_snapshot("PRJ-NOT-FOUND") is None

            repository.create_project(
                project_id="PRJ-REPOSITORY-0004",
                project_name="原始名称",
                owner_display_name="测试用户",
            )
            session.commit()

            with pytest.raises(IntegrityError):
                repository.create_project(
                    project_id="PRJ-REPOSITORY-0004",
                    project_name="不应覆盖",
                    owner_display_name="测试用户",
                )
            session.rollback()

            context = repository.get_project_context("PRJ-REPOSITORY-0004")
            assert context is not None
            assert context.project_name == "原始名称"
    finally:
        engine.dispose()


def test_repository_does_not_commit_or_write_other_projectmemory_tables(tmp_path: Path) -> None:
    engine, session_factory = migrated_session_factory(tmp_path)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            context = repository.create_project(
                project_id="PRJ-REPOSITORY-0005",
                project_name="事务项目",
                owner_display_name="测试用户",
            )

            assert context.project_id == "PRJ-REPOSITORY-0005"
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
            assert session.scalar(select(func.count()).select_from(PendingUpdate)) == 0
            assert session.scalar(select(func.count()).select_from(AgentTrace)) == 0
            assert session.scalar(select(func.count()).select_from(SessionState)) == 0
            session.rollback()

        with session_factory() as verification_session:
            assert (
                ProjectMemoryRepository(verification_session).get_project_context("PRJ-REPOSITORY-0005")
                is None
            )
    finally:
        engine.dispose()
