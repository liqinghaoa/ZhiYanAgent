"""Offline construction and validation of AG01 AgentRequest payloads without any invocation."""

from __future__ import annotations

from datetime import datetime, timezone
import re

from app.core.ids import generate_request_id, generate_trace_id
from app.schemas.ag01 import (
    Ag01RequestPreparationResult,
    Ag01ResearchInsightPayload,
    RequestPreparationStatus,
)
from app.schemas.agent import AgentRequest
from app.schemas.common import AgentCaller, ErrorItem, RequestedOutput
from app.schemas.entry import Ag00UserInput
from app.schemas.enums import ErrorCode, PrivacyLevel, TaskType
from app.schemas.project import ProjectContextSnapshot, ResearchProjectContext
from app.schemas.router import RouterDecision, RouterDecisionStatus, RouterRouteTarget


AG00_AGENT_ID = "AG00_Zhiyan_Main"
AG00_AGENT_VERSION = "0.2.0-dev"


def prepare_ag01_request(
    user_input: Ag00UserInput,
    project_context: ResearchProjectContext,
    context_snapshot: ProjectContextSnapshot,
    router_decision: RouterDecision,
    *,
    uploaded_file_context: list[dict] | None = None,
) -> Ag01RequestPreparationResult:
    """Build one validated AG01 request only after deterministic local pre-call checks pass.

    ``uploaded_file_context`` is a server-built, bounded parse projection for the
    FileRefs in ``user_input``.  It contains no file bytes or local storage paths.
    The public FileRef remains the authoritative file identity in the request.
    """
    allowed_files = [
        file_ref
        for file_ref in user_input.input_files
        if file_ref.privacy_level is not PrivacyLevel.SENSITIVE_REJECTED
    ]
    if len(allowed_files) != len(user_input.input_files):
        return _blocked_sensitive_file(router_decision)

    if not _is_ag01_research_insight_ready(router_decision):
        return Ag01RequestPreparationResult(
            router_decision=router_decision,
            status=(
                RequestPreparationStatus.BLOCKED
                if router_decision.decision_status is RouterDecisionStatus.BLOCKED
                else RequestPreparationStatus.NEED_USER_INPUT
            ),
            agent_request=None,
            request_json=None,
            errors=router_decision.errors,
        )

    if not _has_text(project_context.research_topic):
        return _missing_required_field(router_decision, "payload.research_topic")
    if not _has_text(project_context.research_background) and not allowed_files:
        return _missing_required_field(router_decision, "payload.research_background_or_document")

    payload = Ag01ResearchInsightPayload(
        research_topic=project_context.research_topic,
        research_background=project_context.research_background,
        existing_ideas=[],
        focus_questions=[user_input.user_query],
        research_constraints=project_context.research_constraints,
        uploaded_document_refs=allowed_files,
    )
    if not payload.requested_tasks:
        return _missing_required_field(router_decision, "payload.requested_tasks")

    payload_json = payload.model_dump(mode="json")
    safe_upload_context = _safe_uploaded_file_context(uploaded_file_context, allowed_files)
    if safe_upload_context:
        # AG01 v3 consumes this projection to make page-level uploaded-PDF
        # sources available to the evidence Gate.  The schema DTO intentionally
        # stays limited to the public FileRef contract, so this transport-only
        # field is added after DTO validation.
        payload_json["uploaded_file_context"] = safe_upload_context

    snapshot_payload = context_snapshot.model_dump(mode="json")
    source_hint = _single_public_source_hint(user_input.user_query)
    if source_hint:
        # AgentRequest.context_snapshot is the public extensible transport
        # object. These are user-provided hints, not verified EvidenceItems.
        snapshot_payload.update(source_hint)

    agent_request = AgentRequest(
        schema_version="1.0.0",
        request_id=generate_request_id(),
        trace_id=generate_trace_id(),
        project_id=project_context.project_id,
        base_project_version=project_context.project_version,
        session_id=user_input.session_id,
        task_type=TaskType.RESEARCH_INSIGHT,
        user_query=user_input.user_query,
        input_files=allowed_files,
        context_snapshot=snapshot_payload,
        payload=payload_json,
        requested_output=RequestedOutput(
            language=user_input.requested_language,
            formats=["structured_json", "summary_text"],
            citation_required=True,
        ),
        caller=AgentCaller(agent_id=AG00_AGENT_ID, agent_version=AG00_AGENT_VERSION),
        created_at=datetime.now(timezone.utc),
    )
    request_json = agent_request.model_dump_json()
    validated_request = AgentRequest.model_validate_json(request_json)
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.READY,
        agent_request=validated_request,
        request_json=request_json,
        errors=[],
    )


def _is_ag01_research_insight_ready(router_decision: RouterDecision) -> bool:
    """Require the exact P3-1 decision shape before allocating request or trace identifiers."""
    return (
        router_decision.detected_task_type is TaskType.RESEARCH_INSIGHT
        and router_decision.route_target is RouterRouteTarget.AG01_RESEARCH_INSIGHT
        and router_decision.decision_status is RouterDecisionStatus.READY
    )


def _missing_required_field(
    router_decision: RouterDecision, field_name: str
) -> Ag01RequestPreparationResult:
    """Block construction locally until one required AG01 research field is supplied."""
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.NEED_USER_INPUT,
        agent_request=None,
        request_json=None,
        errors=[
            ErrorItem(
                error_code=ErrorCode.MISSING_REQUIRED_FIELD,
                message="A required AG01 research-insight field is missing.",
                field=field_name,
                recoverable=True,
                suggested_action="Provide the missing research information before continuing.",
            )
        ],
    )


def _blocked_sensitive_file(router_decision: RouterDecision) -> Ag01RequestPreparationResult:
    """Reject the complete input set when any file is already marked sensitive_rejected."""
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.BLOCKED,
        agent_request=None,
        request_json=None,
        errors=[
            ErrorItem(
                error_code=ErrorCode.SENSITIVE_DATA_REJECTED,
                message="A sensitive-rejected file cannot be passed to a specialist Agent.",
                field="input_files",
                recoverable=True,
                suggested_action="Remove the sensitive file or provide a deidentified replacement.",
            )
        ],
    )


def _has_text(value: str | None) -> bool:
    """Treat absent and whitespace-only persisted context as unavailable without inferring content."""
    return value is not None and bool(value.strip())


def _safe_uploaded_file_context(
    uploaded_file_context: list[dict] | None,
    allowed_files: list,
) -> list[dict]:
    """Keep only bounded server parse projections belonging to transmitted files."""
    if not uploaded_file_context:
        return []
    allowed_by_id = {item.file_id: item for item in allowed_files}
    safe_items: list[dict] = []
    seen_ids: set[str] = set()
    for item in uploaded_file_context:
        if not isinstance(item, dict):
            continue
        file_id = str(item.get("file_id") or "").strip()
        file_ref = allowed_by_id.get(file_id)
        if file_ref is None or file_id in seen_ids:
            continue
        parsed = item.get("parsed")
        if not isinstance(parsed, dict):
            continue
        safe_items.append(
            {
                "file_id": file_id,
                "name": file_ref.file_name,
                "mime_type": file_ref.mime_type,
                "parse_status": str(item.get("parse_status") or "failed"),
                "parsed": parsed,
            }
        )
        seen_ids.add(file_id)
    return safe_items


_DOI_PATTERN = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
_URL_PATTERN = re.compile(r"https?://[^\s<>\]\[）)】]+", re.IGNORECASE)
_TITLE_PATTERN = re.compile(r"《([^》]{1,500})》")


def _single_public_source_hint(user_query: str) -> dict[str, str]:
    """Extract one transparent source hint without claiming it is verified."""
    doi_match = _DOI_PATTERN.search(user_query)
    url_match = _URL_PATTERN.search(user_query)
    title_match = _TITLE_PATTERN.search(user_query)
    if not doi_match and not url_match:
        return {}
    hint: dict[str, str] = {"scope": "single_public_source_user_input"}
    if title_match:
        hint["source_title"] = title_match.group(1).strip()
    if doi_match:
        hint["source_doi"] = doi_match.group(0).rstrip(".,;，；。")
    if url_match:
        hint["source_url"] = url_match.group(0).rstrip(".,;，；。")
    return hint
