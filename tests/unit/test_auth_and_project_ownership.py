"""Offline authentication and cross-user project isolation tests."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory


ROOT = Path(__file__).resolve().parents[2]


def build_release_client(tmp_path: Path) -> tuple[TestClient, object]:
    database_url = f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    client = TestClient(create_app(Settings(APP_ENV="release", DATABASE_URL=database_url, _env_file=None), create_session_factory(engine)))
    return client, engine


def register(client: TestClient, username: str) -> None:
    response = client.post("/api/auth/register", json={"username": username, "password": "strong-pass-123"})
    assert response.status_code == 200


def test_release_requires_auth_and_first_user_owns_new_project(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        assert client.get("/", follow_redirects=False).status_code == 303
        assert client.post("/api/projects/resolve", json={"session_id": "anon"}).status_code == 401
        register(client, "admin")
        resolved = client.post("/api/projects/resolve", json={"session_id": "admin-session"})
        assert resolved.status_code == 200
        assert resolved.json()["project_context"]["owner_display_name"] == "admin"
    finally:
        engine.dispose()


def test_users_cannot_read_or_resolve_each_others_projects(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "alice")
        created = client.post("/api/projects/resolve", json={"session_id": "alice-session"}).json()
        project_id = created["project_context"]["project_id"]
        client.post("/api/auth/logout")
        register(client, "bob")
        assert client.get(f"/api/projects/{project_id}").status_code == 404
        assert client.post("/api/projects/resolve", json={"session_id": "bob-session", "project_id": project_id}).status_code == 404
    finally:
        engine.dispose()


def test_duplicate_username_and_invalid_password_are_safe(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "alice")
        client.post("/api/auth/logout")
        duplicate = client.post("/api/auth/register", json={"username": "alice", "password": "strong-pass-123"})
        assert duplicate.status_code == 409
        invalid = client.post("/api/auth/login", json={"username": "alice", "password": "wrong-pass-123"})
        assert invalid.status_code == 401
    finally:
        engine.dispose()


def test_dashboard_lists_owned_project_and_creates_only_on_explicit_action(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "admin")
        assert client.get("/app").status_code == 200
        listed = client.get("/api/projects/")
        assert listed.status_code == 200 and listed.json()["projects"] == []
        created = client.post("/api/projects/", json={"project_name": "我的研究项目"})
        assert created.status_code == 200
        project_id = created.json()["project_context"]["project_id"]
        listed = client.get("/api/projects/").json()["projects"]
        assert len(listed) == 1 and listed[0]["project_id"] == project_id
    finally:
        engine.dispose()


def test_workspace_tasks_and_memory_items_are_persisted_and_owner_scoped(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "admin")
        project_id = client.post("/api/projects/", json={"project_name": "任务工作区"}).json()["project_context"]["project_id"]
        memory = client.get(f"/api/projects/{project_id}/memory-items")
        assert memory.status_code == 200 and memory.json()["items"] == []
        created = client.post(f"/api/projects/{project_id}/tasks", json={"agent_key": "ag02", "task_prompt": "设计一个可复现实验", "context_refs": []})
        assert created.status_code == 200
        task = created.json()["task"]
        assert task["task_id"].startswith("TSK-") and task["status"] == "draft"
        updated = client.patch(f"/api/projects/{project_id}/tasks/{task['task_id']}/result", json={"result": {"response_status": "partial_success", "summary_text": "已生成方案"}})
        assert updated.status_code == 200 and updated.json()["task"]["status"] == "partial_success"
        listed = client.get(f"/api/projects/{project_id}/tasks")
        assert listed.status_code == 200 and listed.json()["tasks"][0]["task_id"] == task["task_id"]
        client.post("/api/auth/logout")
        register(client, "other")
        assert client.get(f"/api/projects/{project_id}/tasks").status_code == 404
        assert client.get(f"/api/projects/{project_id}/memory-items").status_code == 404
    finally:
        engine.dispose()


def test_workspace_chat_messages_persist_per_chat(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "researcher")
        project_id = client.post("/api/projects/", json={"project_name": "对话记录项目"}).json()["project_context"]["project_id"]
        task = client.post(f"/api/projects/{project_id}/tasks", json={"agent_key": "ag01", "task_prompt": "首条有效输入", "context_refs": []}).json()["task"]
        task_id = task["task_id"]
        assert client.post(f"/api/projects/{project_id}/tasks/{task_id}/messages", json={"role": "user", "content": "第一条问题"}).status_code == 200
        assert client.post(f"/api/projects/{project_id}/tasks/{task_id}/messages", json={"role": "assistant", "content": "第一条回复"}).status_code == 200
        history = client.get(f"/api/projects/{project_id}/tasks/{task_id}/messages")
        assert history.status_code == 200
        assert history.json()["messages"] == [{"role": "user", "content": "第一条问题"}, {"role": "assistant", "content": "第一条回复"}]
    finally:
        engine.dispose()


def test_workspace_chat_restores_only_allow_listed_agent_result_fields(tmp_path: Path) -> None:
    client, engine = build_release_client(tmp_path)
    try:
        register(client, "researcher")
        project_id = client.post("/api/projects/", json={"project_name": "结果恢复项目"}).json()["project_context"]["project_id"]
        task = client.post(f"/api/projects/{project_id}/tasks", json={"agent_key": "ag01", "task_prompt": "核验来源", "context_refs": []}).json()["task"]
        response = client.post(
            f"/api/projects/{project_id}/tasks/{task['task_id']}/messages",
            json={
                "role": "assistant",
                "content": "研究洞察已完成。",
                "display_result": {
                    "call_state": "completed",
                    "response_status": "partial_success",
                    "artifacts": [{"artifact_type": "research_gap", "title": "研究空白", "summary": "待后续验证", "vendor_envelope": "must-not-persist"}],
                    "evidence": [{"title": "公开来源", "doi": "10.1000/example", "evidence_summary": "可核验证据", "api_secret": "must-not-persist"}],
                },
            },
        )
        assert response.status_code == 200
        restored = response.json()["messages"][0]["display_result"]
        assert restored["call_state"] == "completed"
        assert restored["artifacts"] == [{"artifact_type": "research_gap", "title": "研究空白", "summary": "待后续验证"}]
        assert restored["evidence"] == [{"title": "公开来源", "doi": "10.1000/example", "evidence_summary": "可核验证据"}]
        assert "vendor_envelope" not in str(restored)
        assert "api_secret" not in str(restored)
    finally:
        engine.dispose()
