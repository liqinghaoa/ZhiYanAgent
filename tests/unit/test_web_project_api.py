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
            'id="project-session-panel"',
            'id="page-project-name"',
            'class="project-nav"',
            'class="workspace-layout"',
            'id="task-composer"',
            'id="agent-selector"',
            'id="task-timeline"',
            'id="memory-items"',
            'id="context-selection"',
            'id="run-selected-agent"',
            'id="pending-review-visible"',
            'id="pending-review-list"',
            'id="confirm-selected-pending"',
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

        # Development mode permits local use without a browser auth cookie;
        # the sidebar must still discover the same locally owned project.
        listed = client.get("/api/projects/")
        assert listed.status_code == 200
        assert [item["project_id"] for item in listed.json()["projects"]] == [context["project_id"]]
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

        history = client.get(f"/api/projects/{project_id}/version-history")
        assert history.status_code == 200
        assert history.json()["items"][0]["project_version"] == 2
        assert history.json()["items"][0]["change_type"] == "update_project_profile"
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


def test_visible_chat_routes_all_selected_agents_without_a_visible_golden_mode() -> None:
    javascript = (PROJECT_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    html = (PROJECT_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    stylesheet = (PROJECT_ROOT / "app" / "static" / "css" / "app.css").read_text(encoding="utf-8")
    visible_html = html.split('<section class="legacy-compat"', 1)[0]

    assert 'ag01: /研究|文献|方法比较|研究空白|创新|证据|洞察' in javascript
    assert 'ag02: /设计|制定|生成|规划|假设|实验方案|评价指标|统计计划' in javascript
    assert 'ag03: /分析|验证|判断|解读|比较|对比|消融|统计检验' in javascript
    assert 'ag04: /撰写|整理|生成|起草|改写|论文|提纲|章节' in javascript
    assert "/agent-runs/${agentKey}" in javascript
    assert "project_id: state.project?.project_id || null" in javascript
    assert "task_id: chatState.taskId" in javascript
    assert "appendVisibleAgentResult" in javascript
    assert "display_result" in javascript
    assert "entry.display_result" in javascript
    assert "审阅 ${result.new_pending_count} 条待确认建议" in javascript
    assert "confirmSelectedPendingUpdates" in javascript
    assert "pending-updates/confirm-batch" in javascript
    assert "/standalone-agent-runs/ag03" in javascript
    assert "standalone_result_validation" in javascript
    assert "独立结果验证已完成；本次未写入项目。" in javascript
    assert 'id="standalone-ag03-panel"' in visible_html
    assert "仅使用本次填写的数据" in visible_html
    assert ".memory-drawer{height:100dvh;overflow-y:auto}" in stylesheet
    assert "#pending-review-list{display:block;min-height:auto;overflow:visible" in stylesheet
    assert "黄金" not in visible_html
    assert "固定 Demo" not in visible_html


def test_chat_shell_keeps_wait_stop_compact_titles_and_safe_result_presentation() -> None:
    javascript = (PROJECT_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    html = (PROJECT_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
    stylesheet = (PROJECT_ROOT / "app" / "static" / "css" / "app.css").read_text(encoding="utf-8")

    assert "agentWaitHints" in javascript
    assert "已等待 ${minutes}:${seconds}" in javascript
    assert "cancelActiveRequest" in javascript
    assert 'event.key !== "Escape"' in javascript
    assert '"停止本页等待"' in javascript
    assert "compactChatTitle" in javascript
    assert ".slice(0, 5)" in javascript
    assert "hasPresentableValue" in javascript
    assert "autocomplete=\"off\"" in html
    assert 'id="new-project-modal"' in html
    assert "openNewProjectModal" in javascript
    assert 'window.location.assign(`/project/${encodeURIComponent(created.project_context.project_id)}`)' in javascript
    visible_html = html.split('<section class="legacy-compat"', 1)[0]
    assert "工作台" not in visible_html
    assert ".conversation-label{flex:1 1 auto;min-width:0;overflow:hidden" in stylesheet
