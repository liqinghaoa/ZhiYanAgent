"""P5-1 browser entry API tests using only an Alembic-migrated temporary SQLite database."""

from __future__ import annotations

import inspect
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.api.routes import projects as projects_module
from app.api.routes import web as web_module
from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_client(tmp_path: Path) -> tuple[TestClient, object]:
    database_url = f"sqlite:///{(tmp_path / 'web_project_api.db').as_posix()}"
    migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    migration_config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(migration_config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    app = create_app(Settings(APP_ENV="dev", DATABASE_URL=database_url, _env_file=None), session_factory)
    return TestClient(app), engine


def resolve_project(client: TestClient, session_id: str = "web-session-001") -> dict:
    response = client.post("/api/projects/resolve", json={"session_id": session_id})
    assert response.status_code == 200
    return response.json()


def test_index_returns_project_form_review_and_research_insight_entry(tmp_path: Path) -> None:
    client, engine = build_client(tmp_path)
    try:
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]
        for expected in (
            'id="session-id"',
            'id="project-id"',
            'id="profile-form"',
            'id="review-panel"',
            'id="run-ag01"',
            'id="research-insight-query"',
            'id="insight-result-panel"',
            'id="pending-updates-panel"',
            'id="cancel-active-request"',
            'id="review-collection-counts"',
        ):
            assert expected in response.text
    finally:
        engine.dispose()


def test_resolve_creates_then_recovers_one_empty_project(tmp_path: Path) -> None:
    client, engine = build_client(tmp_path)
    try:
        created = resolve_project(client)
        context = created["project_context"]
        assert created["resolution_source"] == "new_project"
        assert context["project_version"] == 1
        assert context["project_stage"] == "new"
        assert context["project_status"] == "active"
        assert context["research_topic"] is None
        assert context["research_background"] is None
        assert context["research_objective"] is None

        restored = resolve_project(client)
        assert restored["resolution_source"] == "session_restore"
        assert restored["project_context"]["project_id"] == context["project_id"]
        assert restored["project_context"]["project_version"] == 1
    finally:
        engine.dispose()


def test_profile_update_noop_conflict_and_review_use_repository_results(tmp_path: Path) -> None:
    client, engine = build_client(tmp_path)
    try:
        created = resolve_project(client, "web-session-profile")
        project_id = created["project_context"]["project_id"]
        profile = {
            "base_project_version": 1,
            "research_topic": "脱敏网页研究主题",
            "research_background": "脱敏网页研究背景",
            "research_objective": "形成可验证的问题",
            "research_constraints": ["仅使用脱敏资料", "需要人工复核"],
        }
        saved = client.patch(f"/api/projects/{project_id}/profile", json=profile)
        assert saved.status_code == 200
        saved_payload = saved.json()
        assert saved_payload["applied"] is True
        assert saved_payload["project_version"] == 2
        assert saved_payload["project_context"]["research_topic"] == profile["research_topic"]
        assert saved_payload["project_context"]["research_constraints"] == profile["research_constraints"]
        assert saved_payload["version_record"]["change_type"] == "update_project_profile"

        retrieved = client.get(f"/api/projects/{project_id}")
        assert retrieved.status_code == 200
        assert retrieved.json()["research_background"] == profile["research_background"]
        assert retrieved.json()["project_version"] == 2

        no_op = client.patch(
            f"/api/projects/{project_id}/profile",
            json={**profile, "base_project_version": 2},
        )
        assert no_op.status_code == 200
        assert no_op.json()["applied"] is False
        assert no_op.json()["project_version"] == 2
        assert no_op.json()["version_record"] is None

        stale = client.patch(f"/api/projects/{project_id}/profile", json=profile)
        assert stale.status_code == 409
        assert stale.json()["errors"][0]["error_code"] == "E201_PROJECT_VERSION_CONFLICT"

        review = client.get(f"/api/projects/{project_id}/review")
        assert review.status_code == 200
        assert review.json()["project_version"] == 2
        assert review.json()["formal_object_count"] == 0
        assert review.json()["pending_update_count"] == 0
        assert review.json()["latest_version_record"]["change_type"] == "update_project_profile"
    finally:
        engine.dispose()


def test_unknown_project_maps_to_e200_without_creating_or_rebinding(tmp_path: Path) -> None:
    client, engine = build_client(tmp_path)
    try:
        response = client.post(
            "/api/projects/resolve",
            json={"session_id": "web-session-missing", "project_id": "PRJ-WEB-MISSING-0001"},
        )
        assert response.status_code == 404
        assert response.json()["errors"][0]["error_code"] == "E200_PROJECT_NOT_FOUND"
        assert client.get("/api/projects/PRJ-WEB-MISSING-0001").status_code == 404
        assert client.get("/api/projects/PRJ-WEB-MISSING-0001/review").status_code == 404
    finally:
        engine.dispose()


def test_web_routes_do_not_read_dotenv_or_embed_transport_details() -> None:
    route_source = inspect.getsource(projects_module) + inspect.getsource(web_module)
    for forbidden in ("httpx.Client", "requests", "Authorization", "api_secret", "flow_id", ".env"):
        assert forbidden not in route_source
