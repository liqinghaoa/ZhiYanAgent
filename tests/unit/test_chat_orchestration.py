"""Offline tests for project-aware Spark follow-ups in the visible chat."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.routes import chat as chat_module
from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import PendingUpdate, ProjectObject


ROOT = Path(__file__).resolve().parents[2]


class RecordingSparkChatClient:
    calls: list[list[dict[str, str]]] = []

    def __init__(self, config) -> None:
        self.config = config

    def complete(self, messages: list[dict[str, str]]) -> dict[str, str]:
        self.__class__.calls.append(messages)
        return {"content": "这是基于既往结果的解释。", "model": self.config.model}


def build_release_client(tmp_path: Path, monkeypatch) -> tuple[TestClient, object, object]:
    database_url = f"sqlite:///{(tmp_path / 'chat_orchestration.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    settings = Settings(
        APP_ENV="release",
        DATABASE_URL=database_url,
        SPARK_API_BASE="https://mock.invalid/v1",
        SPARK_ROUTER_API_PASSWORD="mock-password",
        SPARK_ROUTER_MODEL="4.0Ultra",
        _env_file=None,
    )
    monkeypatch.setattr(chat_module, "SparkChatClient", RecordingSparkChatClient)
    RecordingSparkChatClient.calls = []
    return TestClient(create_app(settings, session_factory)), engine, session_factory


def register(client: TestClient, username: str) -> None:
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": "strong-pass-123"},
    )
    assert response.status_code == 200


def create_project_task(client: TestClient) -> tuple[str, str]:
    project = client.post("/api/projects/", json={"project_name": "解释追问项目"}).json()[
        "project_context"
    ]
    project_id = project["project_id"]
    profile = client.patch(
        f"/api/projects/{project_id}/profile",
        json={
            "base_project_version": project["project_version"],
            "research_topic": "医学图像分割",
            "research_background": "已确认的脱敏研究背景",
            "research_objective": "比较混合架构",
            "research_constraints": ["不得虚构统计结论"],
        },
    )
    assert profile.status_code == 200
    task = client.post(
        f"/api/projects/{project_id}/tasks",
        json={"agent_key": "ag01", "task_prompt": "分析研究空白", "context_refs": []},
    ).json()["task"]
    return project_id, task["task_id"]


def append_message(client: TestClient, project_id: str, task_id: str, role: str, content: str) -> None:
    response = client.post(
        f"/api/projects/{project_id}/tasks/{task_id}/messages",
        json={"role": role, "content": content},
    )
    assert response.status_code == 200


def test_spark_followup_uses_owned_history_and_selected_confirmed_project_context(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, engine, session_factory = build_release_client(tmp_path, monkeypatch)
    try:
        register(client, "researcher")
        project_id, task_id = create_project_task(client)
        append_message(client, project_id, task_id, "user", "请分析这个研究方向。")
        append_message(client, project_id, task_id, "assistant", "AG01 返回了一个受限研究空白。")
        current_question = "这里的受限研究空白是什么意思？"
        append_message(client, project_id, task_id, "user", current_question)
        with session_factory() as session:
            pending_before = int(session.scalar(select(func.count()).select_from(PendingUpdate)) or 0)
            formal_before = int(
                session.scalar(
                    select(func.count()).select_from(ProjectObject).where(
                        ProjectObject.object_collection != "version_history"
                    )
                )
                or 0
            )

        response = client.post(
            "/api/chat/complete",
            json={
                "message": current_question,
                "agent_key": "ag01",
                "project_id": project_id,
                "task_id": task_id,
                "context_refs": ["project-profile", "project-background"],
                "attachments": [],
            },
        )

        assert response.status_code == 200
        assert response.json()["content"] == "这是基于既往结果的解释。"
        assert len(RecordingSparkChatClient.calls) == 1
        messages = RecordingSparkChatClient.calls[0]
        assert messages[-1] == {"role": "user", "content": current_question}
        assert sum(item["content"] == current_question for item in messages) == 1
        assert {"role": "assistant", "content": "AG01 返回了一个受限研究空白。"} in messages
        selected_context = next(
            item["content"] for item in messages if item["role"] == "system" and "用户明确选择" in item["content"]
        )
        assert "医学图像分割" in selected_context
        assert "已确认的脱敏研究背景" in selected_context
        assert "pending_confirmations" not in selected_context
        with session_factory() as session:
            assert int(session.scalar(select(func.count()).select_from(PendingUpdate)) or 0) == pending_before
            formal_after = int(
                session.scalar(
                    select(func.count()).select_from(ProjectObject).where(
                        ProjectObject.object_collection != "version_history"
                    )
                )
                or 0
            )
            assert formal_after == formal_before
    finally:
        engine.dispose()


def test_spark_followup_rejects_cross_user_project_before_client_call(tmp_path: Path, monkeypatch) -> None:
    client, engine, _ = build_release_client(tmp_path, monkeypatch)
    try:
        register(client, "alice")
        project_id, task_id = create_project_task(client)
        client.post("/api/auth/logout")
        register(client, "bob")

        response = client.post(
            "/api/chat/complete",
            json={
                "message": "解释上一条结论。",
                "agent_key": "ag01",
                "project_id": project_id,
                "task_id": task_id,
                "context_refs": [],
                "attachments": [],
            },
        )

        assert response.status_code == 404
        assert response.json() == {"error": "project_not_found"}
        assert RecordingSparkChatClient.calls == []
    finally:
        engine.dispose()


def test_spark_followup_rejects_unconfirmed_or_unknown_context_reference(
    tmp_path: Path,
    monkeypatch,
) -> None:
    client, engine, _ = build_release_client(tmp_path, monkeypatch)
    try:
        register(client, "researcher")
        project_id, task_id = create_project_task(client)

        response = client.post(
            "/api/chat/complete",
            json={
                "message": "解释这个对象。",
                "agent_key": "ag02",
                "project_id": project_id,
                "task_id": task_id,
                "context_refs": ["RQ-UNKNOWN-001"],
                "attachments": [],
            },
        )

        assert response.status_code == 422
        assert response.json() == {"error": "invalid_context_selection"}
        assert RecordingSparkChatClient.calls == []
    finally:
        engine.dispose()


def test_confirmed_context_sanitizer_drops_credential_shaped_fields() -> None:
    value = chat_module._compact_safe_value(
        {
            "title": "允许内容",
            "api_key": "must-not-leave-server",
            "nested": {"Authorization": "Bearer hidden", "summary": "保留摘要"},
        }
    )

    assert value == {"title": "允许内容", "nested": {"summary": "保留摘要"}}
