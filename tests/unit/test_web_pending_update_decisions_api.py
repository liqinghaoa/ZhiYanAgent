"""P5-3 page decision APIs against migrated temporary SQLite only."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, Project, ProjectObject
from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.common import MemoryUpdate


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_client(tmp_path: Path) -> tuple[TestClient, object, object]:
    database_url = f"sqlite:///{(tmp_path / 'web_pending_decisions.db').as_posix()}"
    migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    migration_config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(migration_config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    app = create_app(Settings(APP_ENV="dev", DATABASE_URL=database_url, _env_file=None), session_factory)
    return TestClient(app), engine, session_factory


def create_project(client: TestClient, session_id: str) -> dict:
    response = client.post("/api/projects/resolve", json={"session_id": session_id})
    assert response.status_code == 200
    return response.json()["project_context"]


def candidate_update(
    update_id: str,
    innovation_id: str,
    *,
    base_project_version: int = 1,
    operation: str = "append",
    target_collection: str = "candidate_innovations",
) -> MemoryUpdate:
    return MemoryUpdate.model_validate(
        {
            "update_id": update_id,
            "operation": operation,
            "target_collection": target_collection,
            "target_object_id": innovation_id,
            "base_project_version": base_project_version,
            "new_value": {
                "innovation_id": innovation_id,
                "title": "脱敏网页待确认建议",
                "content_nature": "agent_suggestion",
                "object_status": "proposed",
                "confirmation_status": "pending_user",
                "created_at": "2026-07-11T10:00:00+00:00",
            },
            "reason": "脱敏离线页面确认测试",
            "source_agent": "AG01_ResearchInsight",
            "requires_confirmation": True,
            "confirmation_status": "pending_user",
            "created_at": "2026-07-11T10:00:00+00:00",
        }
    )


def stage_update(session_factory, project_id: str, update: MemoryUpdate) -> None:
    with session_factory() as session:
        ProjectMemoryRepository(session).stage_memory_updates(project_id, [update])
        session.commit()


def formal_object_count(session, project_id: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(ProjectObject)
            .where(ProjectObject.project_id == project_id, ProjectObject.object_collection != "version_history")
        )
        or 0
    )


def test_confirm_pending_update_writes_object_version_record_and_refreshes_review(tmp_path: Path) -> None:
    client, engine, session_factory = build_client(tmp_path)
    try:
        project = create_project(client, "web-confirm-session")
        update = candidate_update("UPD-WEB-CONFIRM-0001", "INN-WEB-CONFIRM-0001")
        stage_update(session_factory, project["project_id"], update)

        response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{update.update_id}/confirm",
            json={"processing_note": "确认写入"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["pending_status"] == "confirmed"
        assert payload["project_version"] == 2
        assert payload["version_record"]["version_record_id"].startswith("VER-")
        assert payload["version_record"]["change_type"] == "append_candidate_innovations"
        assert payload["review"]["formal_object_count"] == 1
        assert payload["review"]["pending_update_count"] == 0
        assert payload["review"]["latest_version_record"]["changed_object_ids"] == [update.target_object_id]

        with session_factory() as session:
            pending = session.get(PendingUpdate, update.update_id)
            project_record = session.get(Project, project["project_id"])
            assert pending is not None and pending.processing_status == "confirmed"
            assert pending.processed_by == "local_demo_user"
            assert project_record is not None and project_record.project_version == 2
            assert formal_object_count(session, project["project_id"]) == 1
            assert session.scalar(
                select(func.count()).select_from(ProjectObject).where(
                    ProjectObject.project_id == project["project_id"],
                    ProjectObject.object_collection == "version_history",
                )
            ) == 1
    finally:
        engine.dispose()


def test_confirm_same_version_batch_writes_once_and_returns_one_review_version(tmp_path: Path) -> None:
    client, engine, session_factory = build_client(tmp_path)
    try:
        project = create_project(client, "web-batch-confirm-session")
        updates = [
            candidate_update("UPD-WEB-BATCH-0001", "INN-WEB-BATCH-0001"),
            candidate_update("UPD-WEB-BATCH-0002", "INN-WEB-BATCH-0002"),
        ]
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            repository.stage_memory_updates(project["project_id"], updates)
            session.commit()

        response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/confirm-batch",
            json={"update_ids": [update.update_id for update in updates], "processing_note": "确认同一批建议"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["pending_status"] == "confirmed"
        assert payload["confirmed_count"] == 2
        assert payload["project_version"] == 2
        assert payload["version_record"]["change_type"] == "append_batch"
        assert payload["review"]["formal_object_count"] == 2
        assert payload["review"]["pending_update_count"] == 0

        with session_factory() as session:
            assert session.get(Project, project["project_id"]).project_version == 2  # type: ignore[union-attr]
            assert formal_object_count(session, project["project_id"]) == 2
            assert all(
                session.get(PendingUpdate, update.update_id).processing_status == "confirmed"  # type: ignore[union-attr]
                for update in updates
            )
    finally:
        engine.dispose()


def test_reject_pending_update_leaves_version_and_formal_objects_unchanged(tmp_path: Path) -> None:
    client, engine, session_factory = build_client(tmp_path)
    try:
        project = create_project(client, "web-reject-session")
        update = candidate_update("UPD-WEB-REJECT-0001", "INN-WEB-REJECT-0001")
        stage_update(session_factory, project["project_id"], update)

        response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{update.update_id}/reject",
            json={"processing_note": "暂不采纳"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["pending_status"] == "rejected"
        assert payload["project_version"] == 1
        assert payload["review"]["formal_object_count"] == 0
        assert payload["review"]["pending_update_count"] == 0
        assert payload["review"]["latest_version_record"] is None

        with session_factory() as session:
            pending = session.get(PendingUpdate, update.update_id)
            project_record = session.get(Project, project["project_id"])
            assert pending is not None and pending.processing_status == "rejected"
            assert project_record is not None and project_record.project_version == 1
            assert formal_object_count(session, project["project_id"]) == 0
            assert session.scalar(select(func.count()).select_from(ProjectObject)) == 0
    finally:
        engine.dispose()


def test_decision_blockers_are_safe_and_preserve_pending_state(tmp_path: Path) -> None:
    client, engine, session_factory = build_client(tmp_path)
    try:
        missing_project = client.post(
            "/api/projects/PRJ-WEB-MISSING-0001/pending-updates/UPD-WEB-MISSING-0001/confirm",
            json={},
        )
        assert missing_project.status_code == 404
        assert missing_project.json()["errors"][0]["error_code"] == "E200_PROJECT_NOT_FOUND"

        project = create_project(client, "web-blocker-session")
        missing_update = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/UPD-WEB-NOT-FOUND-0001/confirm",
            json={},
        )
        assert missing_update.status_code == 404
        assert missing_update.json()["errors"][0]["error_code"] == "E202_OBJECT_NOT_FOUND"

        stale = candidate_update("UPD-WEB-STALE-0001", "INN-WEB-STALE-0001")
        stage_update(session_factory, project["project_id"], stale)
        with session_factory() as session:
            record = session.get(PendingUpdate, stale.update_id)
            assert record is not None
            record.base_project_version = 2
            record.memory_update_json = {**record.memory_update_json, "base_project_version": 2}
            session.commit()
        stale_response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{stale.update_id}/confirm", json={}
        )
        assert stale_response.status_code == 409
        assert stale_response.json()["errors"][0]["error_code"] == "E201_PROJECT_VERSION_CONFLICT"

        unsupported = candidate_update(
            "UPD-WEB-UNSUPPORTED-0001",
            "INN-WEB-UNSUPPORTED-0001",
            target_collection="evidence_graph",
        )
        stage_update(session_factory, project["project_id"], unsupported)
        unsupported_response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{unsupported.update_id}/confirm", json={}
        )
        assert unsupported_response.status_code == 409
        assert unsupported_response.json()["errors"][0]["error_code"] == "E501_OUT_OF_SCOPE"

        first = candidate_update("UPD-WEB-FIRST-0001", "INN-WEB-DUPLICATE-0001")
        stage_update(session_factory, project["project_id"], first)
        assert client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{first.update_id}/confirm", json={}
        ).status_code == 200
        second_attempt = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{first.update_id}/confirm", json={}
        )
        assert second_attempt.status_code == 409
        assert second_attempt.json()["errors"][0]["error_code"] == "E203_OBJECT_STATUS_NOT_ALLOWED"

        duplicate = candidate_update(
            "UPD-WEB-DUPLICATE-0001",
            "INN-WEB-DUPLICATE-0001",
            base_project_version=2,
        )
        stage_update(session_factory, project["project_id"], duplicate)
        duplicate_response = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{duplicate.update_id}/confirm", json={}
        )
        assert duplicate_response.status_code == 409
        assert duplicate_response.json()["errors"][0]["error_code"] == "E100_INVALID_REQUEST"

        with session_factory() as session:
            assert session.get(PendingUpdate, stale.update_id).processing_status == "pending"  # type: ignore[union-attr]
            assert session.get(PendingUpdate, unsupported.update_id).processing_status == "pending"  # type: ignore[union-attr]
            assert session.get(PendingUpdate, duplicate.update_id).processing_status == "pending"  # type: ignore[union-attr]
    finally:
        engine.dispose()


def test_page_contains_single_update_confirmation_and_rejection_controls(tmp_path: Path) -> None:
    client, engine, _session_factory = build_client(tmp_path)
    try:
        response = client.get("/")
        assert response.status_code == 200
        for expected in (
            'id="pending-update-actions-template"',
            'class="pending-confirm"',
            'class="pending-reject secondary-button"',
            "确认写入",
            "拒绝",
        ):
            assert expected in response.text
    finally:
        engine.dispose()
