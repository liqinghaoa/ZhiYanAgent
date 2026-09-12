"""Offline tests for P4-1 AG01 AgentRequest construction and pre-call blocking."""

from __future__ import annotations

import inspect
import re
from datetime import datetime, timezone

from app.schemas.agent import AgentRequest
from app.schemas.common import FileRef
from app.schemas.entry import Ag00UserInput
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget
from app.services import request_preparation as preparation_module
from app.services.request_preparation import prepare_ag01_request


def project_context(
    *,
    project_id: str = "PRJ-PREP-0001",
    project_version: int = 7,
    research_topic: str | None = "脱敏研究主题",
    research_background: str | None = "脱敏研究背景",
    research_constraints: list[str] | None = None,
) -> ResearchProjectContext:
    timestamp = datetime(2026, 7, 11, 10, 0, tzinfo=timezone.utc)
    return ResearchProjectContext(
        schema_version="1.0.0",
        project_id=project_id,
        project_version=project_version,
        project_name="脱敏请求准备项目",
        owner_display_name="测试用户",
        research_domain=[],
        project_stage="research_positioning",
        project_status="active",
        created_at=timestamp,
        updated_at=timestamp,
        research_topic=research_topic,
        research_background=research_background,
        research_objective=None,
        research_constraints=research_constraints or [],
        privacy={
            "contains_sensitive_data": False,
            "deidentification_confirmed": True,
            "blocked_fields": [],
        },
    )


def context_snapshot(context: ResearchProjectContext) -> ProjectContextSnapshot:
    return ProjectContextSnapshot(
        project_id=context.project_id,
        project_version=context.project_version,
        project_stage=context.project_stage,
        research_topic=context.research_topic,
        research_background_summary=context.research_background,
        known_constraints=context.research_constraints,
    )


def user_input(
    *,
    input_files: list[FileRef] | None = None,
    user_query: str = "请分析当前研究空白",
) -> Ag00UserInput:
    return Ag00UserInput(
        user_query=user_query,
        project_id="PRJ-INPUT-IGNORED-0001",
        session_id="SESSION-PREP-0001",
        input_files=input_files or [],
        requested_language="zh-CN",
    )


def ready_router_decision() -> RouterDecision:
    return RouterDecision(
        detected_task_type="research_insight",
        detected_project_stage="research_positioning",
        required_fields_complete=True,
        missing_fields=[],
        route_target="AG01_ResearchInsight",
        decision_status="ready",
        errors=[],
        request_json=None,
    )


def file_ref(file_id: str, privacy_level: str) -> FileRef:
    return FileRef(
        file_id=file_id,
        file_name="脱敏资料.pdf",
        mime_type="application/pdf",
        file_url="/safe-reference.pdf",
        source_type="uploaded_document",
        privacy_level=privacy_level,
        purpose="research_context",
        metadata={"public_reference_only": True},
    )


def test_complete_context_generates_valid_lossless_agent_request_with_fixed_payload() -> None:
    context = project_context(research_constraints=["仅使用公开脱敏资料"])
    snapshot = context_snapshot(context)
    result = prepare_ag01_request(user_input(), context, snapshot, ready_router_decision())

    assert result.status.value == "ready"
    assert result.errors == []
    assert result.agent_request is not None
    assert result.request_json is not None
    request = result.agent_request
    reparsed = AgentRequest.model_validate_json(result.request_json)
    assert reparsed.model_dump(mode="json") == request.model_dump(mode="json")
    assert request.schema_version == "1.0.0"
    assert request.project_id == context.project_id
    assert request.base_project_version == 7
    assert request.session_id == "SESSION-PREP-0001"
    assert request.task_type.value == "research_insight"
    assert request.user_query == "请分析当前研究空白"
    assert request.context_snapshot == snapshot.model_dump(mode="json")
    assert request.caller.agent_id == "AG00_Zhiyan_Main"
    assert request.created_at.tzinfo is not None
    assert re.fullmatch(r"REQ-\d{8}-\d{6}-[A-F0-9]{6}", request.request_id)
    assert re.fullmatch(r"TRC-\d{8}-\d{6}-[A-F0-9]{6}", request.trace_id)
    assert request.request_id != request.trace_id
    assert request.payload == {
        "research_topic": "脱敏研究主题",
        "research_background": "脱敏研究背景",
        "existing_ideas": [],
        "focus_questions": ["请分析当前研究空白"],
        "research_constraints": ["仅使用公开脱敏资料"],
        "uploaded_document_refs": [],
        "knowledge_base_scope": [],
        "requested_tasks": [
            "literature_evidence",
            "method_comparison",
            "research_gap",
            "candidate_innovations",
        ],
    }
    assert request.requested_output is not None
    assert request.requested_output.model_dump() == {
        "language": "zh-CN",
        "formats": ["structured_json", "summary_text"],
        "citation_required": True,
    }


def test_context_version_is_used_and_each_prepared_request_has_fresh_req_and_trace_ids() -> None:
    context = project_context(project_version=9)
    snapshot = context_snapshot(context)
    first = prepare_ag01_request(user_input(), context, snapshot, ready_router_decision())
    second = prepare_ag01_request(user_input(), context, snapshot, ready_router_decision())

    assert first.agent_request is not None and second.agent_request is not None
    assert first.agent_request.base_project_version == 9
    assert second.agent_request.base_project_version == 9
    assert first.agent_request.request_id != second.agent_request.request_id
    assert first.agent_request.trace_id != second.agent_request.trace_id


def test_user_supplied_public_source_hint_is_preserved_without_claiming_verification() -> None:
    context = project_context()
    query = (
        "请核验《A hybrid CNN-Transformer network integrating multiscale spatially detailed "
        "features for medical image segmentation》（DOI: 10.1371/journal.pone.0345549；"
        "https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0345549），并比较方法。"
    )

    result = prepare_ag01_request(
        user_input(user_query=query),
        context,
        context_snapshot(context),
        ready_router_decision(),
    )

    assert result.agent_request is not None
    request = result.agent_request
    assert request.payload["focus_questions"] == [query]
    assert request.context_snapshot["scope"] == "single_public_source_user_input"
    assert request.context_snapshot["source_title"].startswith("A hybrid CNN-Transformer")
    assert request.context_snapshot["source_doi"] == "10.1371/journal.pone.0345549"
    assert request.context_snapshot["source_url"].startswith("https://journals.plos.org/")
    assert "verified" not in request.context_snapshot


def test_request_without_public_source_keeps_original_context_shape() -> None:
    context = project_context()
    snapshot = context_snapshot(context)

    result = prepare_ag01_request(
        user_input(user_query="请比较项目内已确认的两种研究方法"),
        context,
        snapshot,
        ready_router_decision(),
    )

    assert result.agent_request is not None
    assert result.agent_request.context_snapshot == snapshot.model_dump(mode="json")


def test_router_not_ready_never_constructs_request_or_identifiers() -> None:
    not_ready = RouterDecision(
        detected_task_type="research_insight",
        detected_project_stage=None,
        required_fields_complete=False,
        missing_fields=["payload.research_topic"],
        route_target=RouterRouteTarget.NEED_USER_INPUT,
        decision_status=RouterDecisionStatus.NEED_USER_INPUT,
        errors=[],
        request_json=None,
    )

    result = prepare_ag01_request(
        user_input(), project_context(), context_snapshot(project_context()), not_ready
    )

    assert result.status.value == "need_user_input"
    assert result.agent_request is None
    assert result.request_json is None


def test_missing_topic_or_background_without_document_returns_e101_without_request() -> None:
    missing_topic_context = project_context(research_topic=None)
    missing_topic = prepare_ag01_request(
        user_input(),
        missing_topic_context,
        context_snapshot(missing_topic_context),
        ready_router_decision(),
    )
    missing_background_context = project_context(research_background=None)
    missing_background = prepare_ag01_request(
        user_input(),
        missing_background_context,
        context_snapshot(missing_background_context),
        ready_router_decision(),
    )

    assert missing_topic.status.value == "need_user_input"
    assert missing_topic.agent_request is None and missing_topic.request_json is None
    assert missing_topic.errors[0].error_code.value == "E101_MISSING_REQUIRED_FIELD"
    assert missing_topic.errors[0].field == "payload.research_topic"
    assert missing_background.status.value == "need_user_input"
    assert missing_background.agent_request is None and missing_background.request_json is None
    assert missing_background.errors[0].error_code.value == "E101_MISSING_REQUIRED_FIELD"
    assert missing_background.errors[0].field == "payload.research_background_or_document"


def test_deidentified_file_allows_empty_background_and_only_public_fileref_is_transmitted() -> None:
    context = project_context(research_background=None)
    document = file_ref("FILE-PREP-DEIDENTIFIED-0001", "deidentified")

    result = prepare_ag01_request(
        user_input(input_files=[document]), context, context_snapshot(context), ready_router_decision()
    )

    assert result.status.value == "ready"
    assert result.agent_request is not None
    assert result.agent_request.input_files == [document]
    assert result.agent_request.payload["uploaded_document_refs"] == [document.model_dump(mode="json")]
    assert "binary" not in result.agent_request.payload


def test_sensitive_rejected_file_blocks_every_file_and_request_output() -> None:
    context = project_context()
    allowed = file_ref("FILE-PREP-ALLOWED-0001", "deidentified")
    sensitive = file_ref("FILE-PREP-SENSITIVE-0001", "sensitive_rejected")

    result = prepare_ag01_request(
        user_input(input_files=[allowed, sensitive]), context, context_snapshot(context), ready_router_decision()
    )

    assert result.status.value == "blocked"
    assert result.agent_request is None
    assert result.request_json is None
    assert result.errors[0].error_code.value == "E500_SENSITIVE_DATA_REJECTED"


def test_preparation_module_has_no_config_repository_network_or_ag01_client_dependency() -> None:
    module_source = inspect.getsource(preparation_module)
    assert "app.core.config" not in module_source
    assert "app.persistence" not in module_source
    assert "httpx" not in module_source
    assert "requests" not in module_source
    assert ".env" not in module_source
