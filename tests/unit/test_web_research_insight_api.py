"""P5-2 page research-insight tests with injected offline clients only."""

from __future__ import annotations

import inspect
import json
from io import BytesIO
from pathlib import Path
import time
import threading

from alembic import command
from alembic.config import Config
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import func, select

from app.adapters.xingchen.ag01_client import XingchenAg01CallResult, XingchenCallState
from app.api.routes import projects as projects_module
from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import AgentRun, AgentTrace, ChatMessage, PendingUpdate, Project, ProjectObject, User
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


class CommitObservingClient(OfflineClient):
    """Verifies a second connection can observe a run during provider invocation."""

    def __init__(self, *, response: AgentResponse | None, session_factory) -> None:
        super().__init__(response=response)
        self._session_factory = session_factory
        self.observed_running_run = False

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        with self._session_factory() as session:
            self.observed_running_run = session.scalar(
                select(AgentRun.run_id).where(AgentRun.status == "running")
            ) is not None
        return super().invoke(agent_request)


class SlowOfflineClient(OfflineClient):
    def __init__(self, *, response: AgentResponse | None, delay_seconds: float) -> None:
        super().__init__(response=response)
        self.delay_seconds = delay_seconds
        self.started = threading.Event()

    def invoke(self, agent_request: AgentRequest) -> XingchenAg01CallResult:
        self.started.set()
        time.sleep(self.delay_seconds)
        return super().invoke(agent_request)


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
        Settings(
            APP_ENV="dev",
            DATABASE_URL=database_url,
            FILE_STORAGE_ROOT=tmp_path / "uploads",
            _env_file=None,
        ),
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
                file_id="FILE-DEMO-AG01-001",
                section="Abstract",
                page=1,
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
            "update_id", "target_collection", "target_object_id", "display_label", "display_summary",
            "reason", "source_agent", "created_at", "confirmation_status"
        }
        assert "new_value" not in json.dumps(display[0])
        assert display[0]["display_label"]
    finally:
        engine.dispose()


def test_research_insight_passes_project_uploaded_pdf_by_file_ref_and_bounded_parse_context(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=response_with_memory_update())
    client, engine, _session_factory = build_client(tmp_path, offline_client)
    try:
        project = complete_profile(client, create_project(client))
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        pdf = BytesIO()
        writer.write(pdf)
        upload = client.post(
            f"/api/projects/{project['project_id']}/files",
            files={"file": ("uploaded-paper.pdf", pdf.getvalue(), "application/pdf")},
            data={"purpose": "literature_evidence"},
        )
        assert upload.status_code == 200
        uploaded = upload.json()["file"]
        assert uploaded["parse_status"] == "parsed"

        response = client.post(
            f"/api/projects/{project['project_id']}/research-insight",
            json={"session_id": "web-insight-session", "user_query": "请基于上传论文分析研究空白。"},
        )
        assert response.status_code == 200
        assert response.json()["call_state"] == "success"
        assert offline_client.calls == 1
        agent_request = offline_client.requests[0]
        assert [item.file_id for item in agent_request.input_files] == [uploaded["file_id"]]
        assert agent_request.input_files[0].file_url == f"project-file:{uploaded['file_id']}"
        assert agent_request.payload["uploaded_document_refs"][0]["file_id"] == uploaded["file_id"]
        upload_context = agent_request.payload["uploaded_file_context"]
        assert upload_context[0]["file_id"] == uploaded["file_id"]
        assert upload_context[0]["parsed"]["kind"] == "pdf"
        assert "storage_name" not in json.dumps(upload_context)
    finally:
        engine.dispose()


def test_research_insight_evidence_display_keeps_file_and_page_provenance() -> None:
    displayed = projects_module._display_evidence(
        demo_response("AG01_ResearchInsight", TaskType.RESEARCH_INSIGHT)
    )
    assert displayed[0]["evidence_id"] == "EVD-DEMO-AG01-001"
    assert displayed[0]["source_id"] == "SRC-DEMO-AG01-001"
    assert displayed[0]["file_id"] == "FILE-DEMO-AG01-001"
    assert displayed[0]["page"] == 1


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
            json={"session_id": "linked-pipeline-session", "requested_language": "zh-CN", "context_refs": [candidate.memory_update.target_object_id]},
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


def test_normal_ag02_run_uses_real_user_query_and_only_stages_updates(tmp_path: Path) -> None:
    ag01_client = OfflineClient(response=demo_response("AG01_ResearchInsight", TaskType.RESEARCH_INSIGHT))
    ag02_response = demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN)
    ag02_update = ag02_response.memory_updates[0].model_copy(
        update={
            "update_id": "UPD-AG02-NORMAL-0001",
            "target_collection": "hypotheses",
            "target_object_id": "HYP-AG02-NORMAL-0001",
            "new_value": {
                "hypothesis_id": "HYP-AG02-NORMAL-0001",
                "statement": "待用户确认的脱敏实验假设",
                "content_nature": "agent_suggestion",
                "object_status": "proposed",
                "confirmation_status": "pending_user",
                "created_at": "2026-07-11T10:00:00+00:00",
            },
            "source_agent": "AG02_ExperimentDesign",
        }
    )
    ag02_client = OfflineClient(
        response=ag02_response.model_copy(update={"memory_updates": [ag02_update]})
    )
    client, engine, session_factory = build_client(tmp_path, ag01_client, demo_client=ag01_client)
    client.app.state.demo_agent_client_lease_factory = lambda spec: (
        ag02_client if spec.key == "ag02" else ag01_client,
        None,
    )
    try:
        project = create_project(client, session_id="normal-ag02-session")
        seeded = client.post(
            f"/api/projects/{project['project_id']}/demo-agents/ag01",
            json={"session_id": "normal-ag02-session", "requested_language": "zh-CN"},
        )
        assert seeded.status_code == 200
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
        query = "请围绕已确认创新点设计包含假设、评价指标和统计计划的实验。"

        response = client.post(
            f"/api/projects/{project['project_id']}/agent-runs/ag02",
            json={
                "session_id": "normal-ag02-session",
                "user_query": query,
                "requested_language": "zh-CN",
                "context_refs": [candidate.memory_update.target_object_id],
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["execution_mode"] == "project_linked"
        assert payload["user_query"] == query
        assert payload["call_state"] == "success"
        assert payload["new_pending_count"] == 1
        assert ag02_client.calls == 1
        assert ag02_client.requests[0].user_query == query
        with session_factory() as session:
            repository = projects_module.ProjectMemoryRepository(session)
            current_pending = repository.list_pending_updates(project["project_id"])
            assert len(current_pending) == 1
            assert current_pending[0].memory_update.target_object_id == "HYP-AG02-NORMAL-0001"
            formal_objects = session.scalar(
                select(func.count()).select_from(ProjectObject).where(
                    ProjectObject.object_collection != "version_history"
                )
            )
            assert formal_objects == 1
            assert session.get(Project, project["project_id"]).project_version == confirmed.json()["project_version"]  # type: ignore[union-attr]
    finally:
        engine.dispose()


def test_standalone_ag03_uses_only_this_run_results_and_never_writes_by_default(tmp_path: Path) -> None:
    ag01_client = OfflineClient(response=response_with_memory_update())
    ag03_client = OfflineClient(response=demo_response("AG03_ResultValidation", TaskType.RESULT_VALIDATION))
    client, engine, session_factory = build_client(tmp_path, ag01_client, demo_client=ag03_client)
    try:
        # A standalone run is still a visible conversation.  The transcript may
        # persist, but its result must not enter AgentTrace or ProjectMemory.
        with session_factory() as session:
            session.add(User(username="standalone-chat-user", password_hash="x", role="user", status="active"))
            session.commit()
        chat_response = client.post(
            "/api/chat/chats",
            json={"agent_key": "ag03", "project_id": None, "title": "结果验证-请比较模型"},
        )
        assert chat_response.status_code == 200
        chat_id = chat_response.json()["chat"]["chat_id"]
        response = client.post(
            "/api/projects/standalone-agent-runs/ag03",
            json={
                "session_id": "standalone-ag03-test",
                "user_query": "请比较模型结果并说明统计边界。",
                "hypothesis": "改进模型优于基线",
                "experiment_description": "同一测试集上的方法比较",
                "structured_results": [
                    {
                        "experiment_id": "baseline",
                        "metric_name": "dice_score",
                        "value": 0.72,
                        "case_id": "case-01",
                        "method_id": "baseline",
                        "demo_only": True,
                    },
                    {
                        "experiment_id": "enhanced",
                        "metric_name": "dice_score",
                        "value": 0.79,
                        "case_id": "case-01",
                        "method_id": "enhanced",
                        "demo_only": True,
                    },
                ],
                "save_to_project": False,
                "target_project_id": None,
                "chat_id": chat_id,
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["execution_mode"] == "standalone_result_validation"
        assert payload["save_to_project"] is False
        assert payload["trace_persisted"] is False
        assert payload["new_pending_count"] == 0
        assert payload["memory_update_count"] == 0
        assert ag03_client.calls == 1
        request = ag03_client.requests[0]
        assert request.task_type is TaskType.RESULT_VALIDATION
        assert request.project_id.startswith("PRJ-STANDALONE-AG03-")
        assert request.context_snapshot["scope"] == "standalone_ag03_user_provided_results"
        assert set(request.context_snapshot["relevant_objects"]) == {
            "user_provided_results",
            "user_provided_experiment_description",
            "user_provided_hypothesis",
            "hypotheses",
            "experiment_plans",
            "evaluation_metrics",
        }
        assert request.context_snapshot["relevant_objects"]["user_provided_results"][0]["value"] == 0.72
        assert request.payload["structured_results"][0]["demo_only"] is True
        assert request.payload["structured_results"][0]["method_id"] == "baseline"
        assert request.context_snapshot["relevant_objects"]["user_provided_results"][0]["demo_only"] is True
        assert request.context_snapshot["relevant_objects"]["evaluation_metrics"][0]["demo_only"] is True
        assert any("demo_only=true" in constraint for constraint in request.context_snapshot["known_constraints"])
        assert request.payload["result_file_refs"] == []
        assert "results" not in request.context_snapshot["relevant_objects"]
        assert request.context_snapshot["relevant_objects"]["hypotheses"][0]["hypothesis_id"] in request.payload["hypothesis_ids"]
        assert request.context_snapshot["relevant_objects"]["experiment_plans"][0]["experiment_plan_id"] == request.payload["experiment_plan_id"]
        assert request.context_snapshot["relevant_objects"]["evaluation_metrics"][0]["metric_id"] in request.payload["metric_ids"]
        with session_factory() as session:
            assert count(session, AgentTrace) == 0
            assert count(session, PendingUpdate) == 0
            assert count(session, ProjectObject) == 0
            transcript = session.scalars(
                select(ChatMessage).where(ChatMessage.chat_id == chat_id).order_by(ChatMessage.sequence_no)
            ).all()
            assert [(item.role, item.source_type) for item in transcript] == [
                ("user", "user"),
                ("assistant", "ag03"),
            ]
            assert transcript[1].display_result_json is not None
            assert transcript[1].display_result_json["call_state"] == "success"
            assert transcript[1].display_result_json["memory_update_count"] == 0
    finally:
        engine.dispose()


def test_standalone_ag03_only_stages_updates_after_explicit_project_save_choice(tmp_path: Path) -> None:
    ag01_client = OfflineClient(response=response_with_memory_update())
    ag03_response = demo_response("AG03_ResultValidation", TaskType.RESULT_VALIDATION)
    ag03_update = ag03_response.memory_updates[0].model_copy(
        update={
            "update_id": "UPD-AG03-STANDALONE-001",
            "target_collection": "conclusions",
            "target_object_id": "CON-AG03-STANDALONE-001",
            "new_value": {
                "conclusion_id": "CON-AG03-STANDALONE-001",
                "statement": "独立结果验证生成的待确认结论。",
                "content_nature": "agent_suggestion",
                "object_status": "proposed",
                "confirmation_status": "pending_user",
                "created_at": "2026-09-04T00:00:00+00:00",
            },
            "source_agent": "AG03_ResultValidation",
        }
    )
    ag03_client = OfflineClient(response=ag03_response.model_copy(update={"memory_updates": [ag03_update]}))
    client, engine, session_factory = build_client(tmp_path, ag01_client, demo_client=ag03_client)
    try:
        project = create_project(client, session_id="standalone-ag03-save")
        uploaded = client.post(
            f"/api/projects/{project['project_id']}/files",
            files={"file": ("results.csv", "experiment,metric,value\nbaseline,Dice,0.72\nenhanced,Dice,0.79\n", "text/csv")},
            data={"purpose": "experiment_results"},
        )
        assert uploaded.status_code == 200
        file_id = uploaded.json()["file"]["file_id"]
        response = client.post(
            "/api/projects/standalone-agent-runs/ag03",
            json={
                "session_id": "standalone-ag03-save",
                "user_query": "请解读用户本次提供的脱敏结果。",
                "hypothesis": None,
                "experiment_description": "用户提供的独立验证数据",
                "structured_results": [
                    {"experiment_id": "baseline", "metric_name": "dice_score", "value": 0.72},
                    {"experiment_id": "enhanced", "metric_name": "dice_score", "value": 0.79},
                ],
                "result_file_ids": [file_id],
                "save_to_project": True,
                "target_project_id": project["project_id"],
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["execution_mode"] == "standalone_result_validation"
        assert payload["save_to_project"] is True
        assert payload["trace_persisted"] is True
        assert payload["new_pending_count"] == 1
        assert payload["memory_update_count"] == 1
        assert ag03_client.calls == 1
        request = ag03_client.requests[0]
        assert request.project_id == project["project_id"]
        assert request.base_project_version == project["project_version"]
        assert set(request.context_snapshot["relevant_objects"]) == {
            "user_provided_results",
            "user_provided_experiment_description",
            "evaluation_metrics",
        }
        assert request.payload["hypothesis_ids"] == []
        assert request.payload["experiment_plan_id"] == ""
        assert request.payload["requested_analyses"] == ["descriptive_summary"]
        assert request.payload["result_file_refs"] == [file_id]
        assert [item.file_id for item in request.input_files] == [file_id]
        assert request.context_snapshot["result_file_context"][0]["file_id"] == file_id
        with session_factory() as session:
            assert count(session, AgentTrace) == 1
            assert count(session, PendingUpdate) == 1
            assert count(session, ProjectObject) == 0
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "body",
    [
        {
            "session_id": "standalone-invalid-save",
            "user_query": "请验证结果。",
            "structured_results": [{"experiment_id": "baseline", "metric_name": "dice", "value": 0.7}],
            "save_to_project": True,
        },
        {
            "session_id": "standalone-invalid-result",
            "user_query": "请验证结果。",
            "structured_results": [{"experiment_id": "baseline", "metric_name": "dice", "value": "NaN"}],
            "save_to_project": False,
        },
        {
            "session_id": "standalone-missing-hypothesis",
            "user_query": "请验证结果。",
            "analysis_mode": "hypothesis_validation",
            "structured_results": [{"experiment_id": "baseline", "metric_name": "dice", "value": 0.7}],
            "save_to_project": False,
        },
    ],
)
def test_standalone_ag03_rejects_invalid_input_before_invocation(tmp_path: Path, body: dict) -> None:
    offline_client = OfflineClient(response=demo_response("AG03_ResultValidation", TaskType.RESULT_VALIDATION))
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=offline_client)
    try:
        response = client.post("/api/projects/standalone-agent-runs/ag03", json=body)

        assert response.status_code == 422
        assert offline_client.calls == 0
        with session_factory() as session:
            assert count(session, AgentTrace) == 0
            assert count(session, PendingUpdate) == 0
    finally:
        engine.dispose()


def test_chat_specialist_collects_ag02_inputs_before_provider_invocation(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN))
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=offline_client)
    try:
        with session_factory() as session:
            session.add(User(username="readiness-chat-user", password_hash="x", role="user", status="active"))
            session.commit()
        created = client.post(
            "/api/chat/chats",
            json={"agent_key": "ag02", "project_id": None, "title": "实验设计"},
        )
        assert created.status_code == 200
        chat_id = created.json()["chat"]["chat_id"]

        response = client.post(
            f"/api/chat/chats/{chat_id}/run",
            json={"message": "请帮我设计实验。", "execution_target": "specialist"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["response_status"] == "need_user_input"
        assert payload["call_state"] == "not_called"
        assert {item["field"] for item in payload["questions"]} == {
            "research_question", "dataset_conditions", "baselines", "metrics", "resource_constraints",
        }
        assert offline_client.calls == 0
        stored = client.get(f"/api/chat/chats/{chat_id}").json()["chat"]
        assert stored["task_state"]["status"] == "need_user_input"
        assert stored["task_state"]["pending_fields"] == [
            "research_question", "dataset_conditions", "baselines", "metrics", "resource_constraints",
        ]
        messages = client.get(f"/api/chat/chats/{chat_id}/messages").json()["messages"]
        assert [(item["role"], item["source_type"]) for item in messages] == [
            ("user", "user"),
            ("assistant", "ag02"),
        ]
    finally:
        engine.dispose()


def test_chat_specialist_uses_fields_collected_across_ag02_messages(tmp_path: Path) -> None:
    offline_client = OfflineClient(response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN))
    client, engine, session_factory = build_client(tmp_path, offline_client, demo_client=offline_client)
    try:
        with session_factory() as session:
            session.add(User(username="multiturn-chat-user", password_hash="x", role="user", status="active"))
            session.commit()
        chat_id = client.post(
            "/api/chat/chats",
            json={"agent_key": "ag02", "project_id": None, "title": "实验设计"},
        ).json()["chat"]["chat_id"]
        first = client.post(
            f"/api/chat/chats/{chat_id}/run",
            json={
                "message": "研究问题：轻量化 Transformer 是否能提高小样本肝脏分割 Dice？\n数据条件：100 例 CT，按 7:1:2 划分",
                "execution_target": "specialist",
            },
        )
        assert first.json()["response_status"] == "need_user_input"
        assert offline_client.calls == 0

        completed = client.post(
            f"/api/chat/chats/{chat_id}/run",
            json={
                "message": "基线：UNet、nnU-Net\n评价指标：Dice、HD95\n资源约束：单张 24GB GPU，训练不超过 12 小时",
                "execution_target": "specialist",
            },
        )
        assert completed.status_code == 200
        assert completed.json()["response_status"] == "partial_success"
        assert offline_client.calls == 1
        request = offline_client.requests[0]
        assert request.payload["research_question"] == "轻量化 Transformer 是否能提高小样本肝脏分割 Dice？"
        assert request.payload["dataset_conditions"]["user_provided_conditions"] == ["100 例 CT", "按 7:1:2 划分"]
        assert request.payload["existing_baselines"] == ["UNet", "nnU-Net"]
        assert request.payload["evaluation_metrics"] == ["Dice", "HD95"]
        assert request.payload["required_outputs"] == [
            "hypotheses",
            "experiment_matrix",
            "metrics",
            "statistical_plan",
            "implementation_checklist",
        ]
        assert request.payload["available_resources"] == ["单张 24GB GPU", "训练不超过 12 小时"]
    finally:
        engine.dispose()


def test_chat_commits_running_record_before_provider_and_exposes_status(tmp_path: Path) -> None:
    response = demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN)
    bootstrap = OfflineClient(response=response)
    client, engine, session_factory = build_client(tmp_path, bootstrap, demo_client=bootstrap)
    observer = CommitObservingClient(response=response, session_factory=session_factory)
    client.app.state.demo_agent_client_lease_factory = lambda spec: (observer, None)
    try:
        with session_factory() as session:
            session.add(User(username="r4-commit-user", password_hash="x", role="user", status="active"))
            session.commit()
        chat_id = client.post(
            "/api/chat/chats", json={"agent_key": "ag02", "project_id": None, "title": "R4"}
        ).json()["chat"]["chat_id"]
        response = client.post(
            f"/api/chat/chats/{chat_id}/run",
            json={
                "message": "研究问题：是否提高 Dice？\n数据条件：100 例 CT\n基线：UNet\n评价指标：Dice\n资源约束：单张 GPU",
                "execution_target": "specialist",
            },
        )

        assert response.status_code == 200
        assert observer.observed_running_run
        run_id = response.json()["run_id"]
        run = client.get(f"/api/chat/chats/{chat_id}/runs/{run_id}")
        assert run.status_code == 200
        assert run.json()["run"]["status"] == "partial_success"
        assert run.json()["run"]["created_at"] is not None
        assert run.json()["run"]["completed_at"] is not None
        assert client.get(f"/api/chat/chats/{chat_id}/runs").json()["runs"][0]["run_id"] == run_id
    finally:
        engine.dispose()


def test_chat_background_header_returns_queued_then_persists_result(tmp_path: Path) -> None:
    response = demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN)
    offline = OfflineClient(response=response)
    client, engine, session_factory = build_client(tmp_path, offline, demo_client=offline)
    try:
        with session_factory() as session:
            session.add(User(username="r4-background-user", password_hash="x", role="user", status="active"))
            session.commit()
        chat_id = client.post(
            "/api/chat/chats", json={"agent_key": "ag02", "project_id": None, "title": "R4 后台"}
        ).json()["chat"]["chat_id"]
        queued = client.post(
            f"/api/chat/chats/{chat_id}/run",
            headers={"X-Zhiyan-Background": "1"},
            json={
                "message": "研究问题：是否提高 Dice？\n数据条件：100 例 CT\n基线：UNet\n评价指标：Dice\n资源约束：单张 GPU",
                "execution_target": "specialist",
            },
        )
        assert queued.status_code == 200
        assert queued.json()["response_status"] == "queued"
        run_id = queued.json()["run_id"]
        for _ in range(30):
            state = client.get(f"/api/chat/chats/{chat_id}/runs/{run_id}").json()["run"]["status"]
            if state != "running":
                break
            time.sleep(0.05)
        assert state == "partial_success"
        assert offline.calls == 1
    finally:
        engine.dispose()


def test_failed_background_run_retries_from_its_persisted_request_snapshot(tmp_path: Path) -> None:
    offline = OfflineClient(response=None, call_state=XingchenCallState.FAILED)
    client, engine, session_factory = build_client(tmp_path, offline, demo_client=offline)
    try:
        with session_factory() as session:
            session.add(User(username="r4-retry-user", password_hash="x", role="user", status="active"))
            session.commit()
        chat_id = client.post("/api/chat/chats", json={"agent_key": "ag02", "title": "R4 重试"}).json()["chat"]["chat_id"]
        queued = client.post(
            f"/api/chat/chats/{chat_id}/run", headers={"X-Zhiyan-Background": "1"},
            json={"message": "研究问题：是否提高 Dice？\n数据条件：100 例 CT\n基线：UNet\n评价指标：Dice\n资源约束：单张 GPU", "execution_target": "specialist"},
        ).json()
        run_id = queued["run_id"]
        for _ in range(30):
            failed = client.get(f"/api/chat/chats/{chat_id}/runs/{run_id}").json()["run"]
            if failed["status"] != "running": break
            time.sleep(0.05)
        assert failed["status"] == "failed"
        offline.response = demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN)
        offline.call_state = XingchenCallState.SUCCESS
        retried = client.post(f"/api/chat/chats/{chat_id}/runs/{run_id}/retry")
        assert retried.status_code == 200
        assert retried.json()["run"]["retry_of_run_id"] == run_id
        assert retried.json()["run"]["attempt_no"] == 2
        with session_factory() as session:
            source_snapshot = session.get(AgentRun, run_id).request_snapshot_json
            retry_snapshot = session.get(AgentRun, retried.json()["run"]["run_id"]).request_snapshot_json
            assert retry_snapshot["request_id"] != source_snapshot["request_id"]
            assert retry_snapshot["trace_id"] != source_snapshot["trace_id"]
    finally:
        engine.dispose()


def test_background_agent_timeout_ends_run_without_waiting_for_slow_client(tmp_path: Path) -> None:
    slow = SlowOfflineClient(response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN), delay_seconds=1.2)
    client, engine, session_factory = build_client(tmp_path, slow, demo_client=slow)
    client.app.state.settings.ag02_execution_timeout_seconds = 1
    try:
        with session_factory() as session:
            session.add(User(username="r4-timeout-user", password_hash="x", role="user", status="active")); session.commit()
        chat_id = client.post("/api/chat/chats", json={"agent_key": "ag02", "title": "超时"}).json()["chat"]["chat_id"]
        queued = client.post(f"/api/chat/chats/{chat_id}/run", headers={"X-Zhiyan-Background": "1"}, json={"message": "研究问题：是否提高 Dice？\n数据条件：100 例 CT\n基线：UNet\n评价指标：Dice\n资源约束：单张 GPU", "execution_target": "specialist"}).json()
        assert slow.started.wait(0.5)
        for _ in range(40):
            run = client.get(f"/api/chat/chats/{chat_id}/runs/{queued['run_id']}").json()["run"]
            if run["status"] != "running": break
            time.sleep(0.05)
        assert run["status"] == "failed"
        assert run["failure_category"] == "timeout"
    finally:
        engine.dispose()


def test_slow_background_agent_does_not_block_second_project_write(tmp_path: Path) -> None:
    slow = SlowOfflineClient(response=demo_response("AG02_ExperimentDesign", TaskType.EXPERIMENT_DESIGN), delay_seconds=0.8)
    client, engine, session_factory = build_client(tmp_path, slow, demo_client=slow)
    try:
        with session_factory() as session:
            session.add(User(username="r4-concurrent-user", password_hash="x", role="user", status="active")); session.commit()
        chat_id = client.post("/api/chat/chats", json={"agent_key": "ag02", "title": "并发"}).json()["chat"]["chat_id"]
        client.post(f"/api/chat/chats/{chat_id}/run", headers={"X-Zhiyan-Background": "1"}, json={"message": "研究问题：是否提高 Dice？\n数据条件：100 例 CT\n基线：UNet\n评价指标：Dice\n资源约束：单张 GPU", "execution_target": "specialist"})
        assert slow.started.wait(0.5)
        started = time.monotonic()
        project = client.post("/api/projects/", json={"project_name": "并发写入项目"})
        assert project.status_code == 200
        assert time.monotonic() - started < 0.5
    finally:
        engine.dispose()


@pytest.mark.parametrize("agent_key", ["ag03", "ag04"])
def test_normal_later_agent_run_blocks_without_prerequisites_and_does_not_write(
    tmp_path: Path,
    agent_key: str,
) -> None:
    downstream = OfflineClient(
        response=demo_response(
            "AG03_ResultValidation" if agent_key == "ag03" else "AG04_AcademicOutput",
            TaskType.RESULT_VALIDATION if agent_key == "ag03" else TaskType.ACADEMIC_OUTPUT,
        )
    )
    client, engine, session_factory = build_client(tmp_path, downstream, demo_client=downstream)
    try:
        project = create_project(client, session_id=f"normal-{agent_key}-blocked")
        with session_factory() as session:
            trace_count_before = count(session, AgentTrace)
            pending_count_before = count(session, PendingUpdate)

        response = client.post(
            f"/api/projects/{project['project_id']}/agent-runs/{agent_key}",
            json={
                "session_id": f"normal-{agent_key}-blocked",
                "user_query": "请执行当前阶段的专业任务。",
                "requested_language": "zh-CN",
                "context_refs": [],
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["execution_mode"] == "project_linked"
        assert payload["call_state"] == "blocked"
        assert payload["response_status"] == "blocked"
        assert payload["trace_persisted"] is False
        assert payload["new_pending_count"] == 0
        assert downstream.calls == 0
        with session_factory() as session:
            assert count(session, AgentTrace) == trace_count_before
            assert count(session, PendingUpdate) == pending_count_before
            assert count(session, ProjectObject) == 0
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
                "evidence_id": "EVD-DEMO-AG01-001",
                "source_id": "SRC-DEMO-AG01-001",
                "title": "Medical Image Segmentation Using Transformer Networks",
                "authors": ["Karimi D", "Dou H", "Gholipour A"],
                "year": 2022,
                "venue_or_publisher": "IEEE Access",
                "doi": "10.1109/ACCESS.2022.3156894",
                "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9159704/",
                "file_id": "FILE-DEMO-AG01-001",
                "section": "Abstract",
                "page": 1,
                "evidence_summary": "开放全文报告了 Transformer 与 FCN 架构在两个数据集上的受控比较。",
                "evidence_level": "B_peer_reviewed",
                "verification_status": "verified_metadata",
                "access_status": "open_access",
            }
        ]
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
