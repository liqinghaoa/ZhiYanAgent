"""P5-2 page research-insight tests with injected offline clients only."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.adapters.xingchen.ag01_client import XingchenAg01CallResult, XingchenCallState
from app.api.routes import projects as projects_module
from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject
from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import Artifact, ErrorItem, EvidenceItem
from app.schemas.enums import (
    ArtifactType,
    ConfirmationStatus,
    ContentNature,
    ErrorCode,
    EvidenceLevel,
    EvidenceRelation,
    ObjectStatus,
    TaskType,
)
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"


class OfflineClient:
    """A test-only AG01 boundary that returns a correlated, validated response."""

    def __init__(self, *, response: AgentResponse | None, call_state: XingchenCallState = XingchenCallState.SUCCESS) -> None:
        self.response = response
        self.call_state = call_state
        self.calls = 0
        self.requests: list[AgentRequest] = []

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        self.calls += 1
        self.requests.append(agent_request)
        if self.response is None:
            return XingchenAg01CallResult(
                call_state=self.call_state,
                agent_response=None,
                response_json=None,
                errors=[
                    ErrorItem(
                        error_code=ErrorCode.SUBFLOW_FAILED,
                        message="脱敏离线调用失败。",
                        field=None,
                        recoverable=True,
                        suggested_action="离线测试。",
                    )
                ],
            )
        memory_updates = [
            update.model_copy(update={"base_project_version": agent_request.base_project_version})
            for update in self.response.memory_updates
        ]
        response = self.response.model_copy(
            update={
                "request_id": agent_request.request_id,
                "trace_id": agent_request.trace_id,
                "project_id": agent_request.project_id,
                "base_project_version": agent_request.base_project_version,
                "memory_updates": memory_updates,
            }
        )
        return XingchenAg01CallResult(
            call_state=self.call_state,
            agent_response=response,
            response_json=response.model_dump_json(),
            errors=[],
        )


class BlockedRouter:
    """Test-only deterministic output proving a blocked Router never invokes AG01."""

    def decide(self, routing_input) -> RouterDecision:
        return RouterDecision(
            detected_task_type=routing_input.task_type,
            detected_project_stage=routing_input.project_stage,
            required_fields_complete=False,
            route_target=RouterRouteTarget.AGENT_UNAVAILABLE,
            decision_status=RouterDecisionStatus.BLOCKED,
            errors=[
                ErrorItem(
                    error_code=ErrorCode.AGENT_UNAVAILABLE,
                    message="测试受控阻断。",
                    field=None,
                    recoverable=True,
                    suggested_action="离线测试。",
                )
            ],
        )


def build_client(
    tmp_path: Path,
    offline_client: OfflineClient,
    demo_client: OfflineClient | None = None,
) -> tuple[TestClient, object, object]:
    database_url = f"sqlite:///{(tmp_path / 'web_research_insight.db').as_posix()}"
    migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    migration_config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(migration_config, "head")
    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    app = create_app(
        Settings(APP_ENV="dev", DATABASE_URL=database_url, _env_file=None),
        session_factory,
        ag01_client_lease_factory=lambda: (offline_client, None),
        demo_agent_client_lease_factory=lambda spec: (demo_client or offline_client, None),
    )
    return TestClient(app), engine, session_factory


def create_project(client: TestClient, session_id: str = "web-insight-session") -> dict:
    response = client.post("/api/projects/resolve", json={"session_id": session_id})
    assert response.status_code == 200
    return response.json()["project_context"]


def complete_profile(client: TestClient, project: dict) -> dict:
    response = client.patch(
        f"/api/projects/{project['project_id']}/profile",
        json={
            "base_project_version": project["project_version"],
            "research_topic": "脱敏网页主题",
            "research_background": "脱敏网页背景",
            "research_objective": "脱敏网页目标",
            "research_constraints": ["人工复核"],
        },
    )
    assert response.status_code == 200
    return response.json()["project_context"]


def response_with_memory_update() -> AgentResponse:
    return AgentResponse.model_validate_json(
        (FIXTURES / "ag01_execution_mock_partial_success.json").read_text(encoding="utf-8")
    )


def demo_response(agent_id: str, task_type: TaskType) -> AgentResponse:
    evidence = (
        [
            EvidenceItem(
                evidence_id="EVD-DEMO-AG01-001",
                source_id="SRC-DEMO-AG01-001",
                source_type="journal_article",
                evidence_level=EvidenceLevel.B_PEER_REVIEWED,
                title="Medical Image Segmentation Using Transformer Networks",
                authors=["Karimi D", "Dou H", "Gholipour A"],
                year=2022,
                venue_or_publisher="IEEE Access",
                doi="10.1109/ACCESS.2022.3156894",
                url="https://pmc.ncbi.nlm.nih.gov/articles/PMC9159704/",
                file_id=None,
                section="Abstract",
                page=None,
                evidence_summary="开放全文报告了 Transformer 与 FCN 架构在两个数据集上的受控比较。",
                content_nature=ContentNature.DOCUMENT_FACT,
                supports_claim_ids=[],
                relation=EvidenceRelation.SUPPORTS,
                relevance_score=0.9,
                verification_status="verified_metadata",
                access_status="open_access",
                created_by="AG01_ResearchInsight",
                created_at="2026-09-01T00:00:00+00:00",
            )
        ]
        if agent_id == "AG01_ResearchInsight"
        else []
    )
    return response_with_memory_update().model_copy(
        update={
            "agent_id": agent_id,
            "task_type": task_type,
            "evidence": evidence,
            "artifacts": [
                Artifact(
                    artifact_id="ART-DEMO-OUTPUT-001",
                    artifact_type=ArtifactType.RESEARCH_HYPOTHESIS_SET,
                    title="固定 Demo 主要产出",
                    content_type="application/json",
                    summary="用于验证结果卡片仅呈现公共产物。",
                    content={"hypothesis": "示例假设"},
                    structured_data={"display_group": "主要产出"},
                    file_ref=None,
                    source_agent=agent_id,
                    source_agent_version="0.2.0-dev",
                    object_status=ObjectStatus.PROPOSED,
                    confirmation_status=ConfirmationStatus.PENDING_USER,
                    evidence_ids=[],
                    created_at="2026-09-01T00:00:00+00:00",
                    version=1,
                )
            ],
        }
    )


def count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_missing_profile_blocks_before_client_or_trace(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    client, engine, session_factory = build_client(tmp_path, offline_client)
    try:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请分析。"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["call_state"] == "not_called"
        assert payload["preparation_status"] == "need_user_input"
        assert payload["artifacts"] == []
        assert payload["evidence"] == []
        assert payload["elapsed_ms"] is None
        assert payload["trace_persisted"] is False
        assert payload["errors"][0]["error_code"] == "E101_MISSING_REQUIRED_FIELD"
        assert offline_client.calls == 0
        with session_factory() as session:
            assert count(session, AgentTrace) == 0
    finally:
        engine.dispose()


def test_blocked_router_never_invokes_client_or_writes_trace(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    client, engine, session_factory = build_client(tmp_path, offline_client)
    try:
        project = complete_profile(client, create_project(client))
        client.app.state.router = BlockedRouter()
        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请分析。"},
        )
        assert response.status_code == 200
        assert response.json()["call_state"] == "not_called"
        assert response.json()["preparation_status"] == "blocked"
        assert response.json()["errors"][0]["error_code"] == "E300_AGENT_UNAVAILABLE"
        assert offline_client.calls == 0
        with session_factory() as session:
            assert count(session, AgentTrace) == 0
    finally:
        engine.dispose()


def test_partial_success_persists_trace_and_pending_update_without_object_or_version_change(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    client, engine, session_factory = build_client(tmp_path, offline_client)
    try:
        project = complete_profile(client, create_project(client))
        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请给出研究洞察。"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["call_state"] == "success"
        assert payload["failure_category"] is None
        assert payload["correlation_checks"] is None
        assert payload["response_status"] == "partial_success"
        assert isinstance(payload["artifacts"], list)
        assert isinstance(payload["evidence"], list)
        assert isinstance(payload["elapsed_ms"], int) and payload["elapsed_ms"] >= 0
        assert payload["trace_persisted"] is True
        assert payload["new_pending_count"] == 1
        assert payload["pending_update_count"] == 1
        assert payload["project_version"] == project["project_version"]
        assert offline_client.calls == 1
        with session_factory() as session:
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 1
            formal_object_count = session.scalar(
                select(func.count()).select_from(ProjectObject).where(ProjectObject.object_collection != "version_history")
            )
            assert formal_object_count == 0
            persisted_project = session.get(Project, project["project_id"])
            assert persisted_project is not None and persisted_project.project_version == project["project_version"]

        pending = client.get(f"/api/projects/{project['project_id']}/pending-updates")
        assert pending.status_code == 200
        display = pending.json()["pending_updates"]
        assert len(display) == 1
        assert set(display[0]) == {
            "update_id", "target_collection", "reason", "source_agent", "created_at", "confirmation_status"
        }
        assert "new_value" not in json.dumps(display[0])
    finally:
        engine.dispose()


def test_partial_success_without_updates_writes_trace_but_no_pending_record(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update().model_copy(update={"memory_updates": []}))
    client, engine, session_factory = build_client(tmp_path, offline_client)
    try:
        project = complete_profile(client, create_project(client))
        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请分析。"},
        )
        assert response.status_code == 200
        assert response.json()["response_status"] == "partial_success"
        assert response.json()["new_pending_count"] == 0
        assert response.json()["pending_update_count"] == 0
        with session_factory() as session:
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 0
    finally:
        engine.dispose()


def test_failed_client_writes_safe_trace_without_staging(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=None, call_state=XingchenCallState.FAILED)
    client, engine, session_factory = build_client(tmp_path, offline_client)
    try:
        project = complete_profile(client, create_project(client))
        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请分析。"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["call_state"] == "failed"
        assert payload["response_status"] is None
        assert payload["new_pending_count"] == 0
        assert payload["errors"][0]["error_code"] == "E302_SUBFLOW_FAILED"
        with session_factory() as session:
            trace = session.scalar(select(AgentTrace))
            assert trace is not None and trace.response_json is None
            assert trace.error_code == "E302_SUBFLOW_FAILED"
            assert count(session, PendingUpdate) == 0
            assert session.get(Project, project["project_id"]).project_version == project["project_version"]  # type: ignore[union-attr]
    finally:
        engine.dispose()


def test_fixed_ag02_template_stages_updates_without_formal_writes(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    ag02_client = OfflineClient(
        response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN)
    )
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=ag02_client)
    try:
        project = create_project(client, session_id="fixed-demo-session")
        response = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag02",
            json={"session_id": "fixed-demo-session", "requested_language": "zh-CN"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["agent_key"] == "ag02"
        assert payload["call_state"] == "success"
        assert payload["response_status"] == "partial_success"
        assert payload["template_input"]
        assert payload["expected_outputs"]
        assert payload["artifacts"]
        assert isinstance(payload["elapsed_ms"], int) and payload["elapsed_ms"] >= 0
        assert payload["trace_persisted"] is True
        assert payload["new_pending_count"] == 1
        assert ag02_client.calls == 1
        with session_factory() as session:
            trace = session.scalar(select(AgentTrace))
            assert trace is not None and trace.agent_id == "AG02_ExperimentDesign"
            assert count(session, PendingUpdate) == 1
            formal_object_count = session.scalar(
                select(func.count()).select_from(ProjectObject).where(ProjectObject.object_collection != "version_history")
            )
            assert formal_object_count == 0
    finally:
        engine.dispose()


def test_ag02_demo_links_to_confirmed_ag01_object_when_project_has_upstream_memory(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    ag01_client = OfflineClient(response=demo_response("AG01_ResearchInsight", TaskType.RESEARCH_INSIGHT))
    ag02_client = OfflineClient(response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN))
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=ag01_client)
    client.app.state.demo_agent_client_lease_factory = lambda spec: (ag02_client if spec.key == "ag02" else ag01_client, None)
    try:
        project = create_project(client, session_id="linked-pipeline-session")
        ag01 = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag01",
            json={"session_id": "linked-pipeline-session", "requested_language": "zh-CN"},
        )
        assert ag01.status_code == 200
        with session_factory() as session:
            repository = projects_module.ProjectMemoryRepository(session)
            pending = repository.list_pending_updates(project["project_id"])
            candidate = next(
                item for item in pending if item.memory_update.target_collection == "candidate_innovations"
            )
        confirmed = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{candidate.update_id}/confirm",
            json={},
        )
        assert confirmed.status_code == 200
        confirmed_project_version = confirmed.json()["project_version"]
        ag02 = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag02",
            json={"session_id": "linked-pipeline-session", "requested_language": "zh-CN"},
        )
        assert ag02.status_code == 200
        assert ag02.json()["execution_mode"] == "project_linked"
        assert ag02_client.calls == 1
        linked_request = ag02_client.requests[0]
        assert linked_request.base_project_version == confirmed_project_version
        assert linked_request.payload["selected_innovation_ids"] == [candidate.memory_update.target_object_id]
        assert linked_request.context_snapshot["selected_object_refs"]["innovation_ids"] == [
            candidate.memory_update.target_object_id
        ]
        assert linked_request.context_snapshot["relevant_objects"]["candidate_innovations"][0]["confirmation_status"] == (
            "user_confirmed"
        )
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("agent_key", "missing_collection"),
    [("ag03", "hypotheses"), ("ag04", "research_questions")],
)
def test_later_demo_agents_block_until_their_required_objects_are_confirmed(
    tmp_path: Path,
    agent_key: str,
    missing_collection: str,
) -> None:
    ag01_client = OfflineClient(response=demo_response("AG01_ResearchInsight", TaskType.RESEARCH_INSIGHT))
    downstream_client = OfflineClient(response=demo_response(
        "AG03_ResultValidation" if agent_key == "ag03" else "AG04_AcademicOutput",
        TaskType.RESULT_VALIDATION if agent_key == "ag03" else TaskType.ACADEMIC_OUTPUT,
    ))
    client, engine, session_factory = build_client(tmp_path, ag01_client, demo_client=ag01_client)
    client.app.state.demo_agent_client_lease_factory = lambda spec: (
        downstream_client if spec.key == agent_key else ag01_client,
        None,
    )
    try:
        project = create_project(client, session_id="linked-block-session")
        ag01 = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag01",
            json={"session_id": "linked-block-session", "requested_language": "zh-CN"},
        )
        assert ag01.status_code == 200
        with session_factory() as session:
            repository = projects_module.ProjectMemoryRepository(session)
            candidate = next(
                item
                for item in repository.list_pending_updates(project["project_id"])
                if item.memory_update.target_collection == "candidate_innovations"
            )
        confirmed = client.post(
            f"/api/projects/{project['project_id']}/pending-updates/{candidate.update_id}/confirm",
            json={},
        )
        assert confirmed.status_code == 200

        blocked = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/{agent_key}",
            json={"session_id": "linked-block-session", "requested_language": "zh-CN"},
        )
        payload = blocked.json()
        assert blocked.status_code == 200
        assert payload["call_state"] == "blocked"
        assert payload["response_status"] == "blocked"
        assert payload["elapsed_ms"] is None
        assert payload["trace_persisted"] is False
        assert payload["error_count"] == 1
        assert payload["errors"][0]["error_code"] == "E203_OBJECT_STATUS_NOT_ALLOWED"
        assert missing_collection in payload["missing_collections"]
        assert downstream_client.calls == 0
    finally:
        engine.dispose()


def test_fixed_ag01_template_uses_the_demo_boundary_and_stages_without_formal_writes(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    ag01_client = OfflineClient(
        response=demo_response("AG01_ResearchInsight", TaskType.RESEARCH_INSIGHT)
    )
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=ag01_client)
    try:
        project = create_project(client, session_id="fixed-demo-session")
        response = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag01",
            json={"session_id": "fixed-demo-session", "requested_language": "zh-CN"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["agent_key"] == "ag01"
        assert payload["call_state"] == "success"
        assert payload["response_status"] == "partial_success"
        assert payload["failure_category"] is None
        assert payload["http_status"] is None
        assert payload["artifacts"]
        assert payload["evidence"] == [
            {
                "title": "Medical Image Segmentation Using Transformer Networks",
                "authors": ["Karimi D", "Dou H", "Gholipour A"],
                "year": 2022,
                "venue_or_publisher": "IEEE Access",
                "doi": "10.1109/ACCESS.2022.3156894",
                "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9159704/",
                "section": "Abstract",
                "evidence_summary": "开放全文报告了 Transformer 与 FCN 架构在两个数据集上的受控比较。",
                "evidence_level": "B_peer_reviewed",
                "verification_status": "verified_metadata",
                "access_status": "open_access",
            }
        ]
        assert "evidence_id" not in payload["evidence"][0]
        assert "source_id" not in payload["evidence"][0]
        assert ag01_client.calls == 1
        with session_factory() as session:
            trace = session.scalar(select(AgentTrace))
            assert trace is not None and trace.agent_id == "AG01_ResearchInsight"
            assert count(session, PendingUpdate) == 1
            formal_object_count = session.scalar(
                select(func.count()).select_from(ProjectObject).where(ProjectObject.object_collection != "version_history")
            )
            assert formal_object_count == 0
    finally:
        engine.dispose()


def test_page_exposes_all_four_fixed_demo_agent_controls(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    client, engine, _session_factory = build_client(tmp_path, offline_client)
    try:
        response = client.get("/")

        assert response.status_code == 200
        page = response.text
        for control_id in ("run-ag01-demo", "run-ag02", "run-ag03", "run-ag04"):
            assert control_id in page
        for expected in ("取消本次调用", "请求状态", "引用核验", "insight-artifacts", "insight-evidence"):
            assert expected in page
        assert "待确认更新" in page
        assert "填充固定 Demo 项目资料" in page
    finally:
        engine.dispose()


def test_page_and_routes_are_offline_only_until_the_explicit_client_boundary() -> None:
    route_source = inspect.getsource(projects_module)
    assert ".env" not in route_source
    assert "httpx.Client" not in route_source
    assert "XingchenAg01Client(" not in route_source
