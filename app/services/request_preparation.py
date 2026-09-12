"""Offline construction and validation of AG01 AgentRequest payloads without any invocation."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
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

# P006：AG01 请求体积控制。星辰平台对 parameters 存在约 64 KB 上限，超限后参数被
# 静默丢弃（工作流随即回落到 DEBUG 占位请求，AG00 只能看到关联校验失败）。因此
# uploaded_file_context 必须按真实字节预算裁剪，并在组装处保留两道守卫：
# 超过警戒线记 warning，超过硬上限自动降级为引用式，绝不能静默超限。
UPLOAD_CONTEXT_BUDGET_BYTES = 24576        # 24 KB：所有文件 excerpts 文本的累计预算
UPLOAD_CONTEXT_MAX_EXCERPT_CHARS = 2000    # 单条 excerpt 文本字符上限
UPLOAD_CONTEXT_FALLBACK_CHARS = 200        # 预算用尽后，文件保留的首条摘要字符数
REQUEST_JSON_WARN_BYTES = 32768            # 32 KB：超过即记 warning（上下文已裁剪）
REQUEST_JSON_HARD_LIMIT_BYTES = 49152      # 48 KB：超过即降级为引用式

logger = logging.getLogger(__name__)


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
    agent_request, request_json = _guard_request_size(agent_request, payload_json)
    validated_request = AgentRequest.model_validate_json(request_json)
    return Ag01RequestPreparationResult(
        router_decision=router_decision,
        status=RequestPreparationStatus.READY,
        agent_request=validated_request,
        request_json=request_json,
        errors=[],
    )


def _guard_request_size(agent_request: AgentRequest, payload_json: dict) -> tuple[AgentRequest, str]:
    """Enforce the AG01 transport size policy and never let an oversized request leave silently.

    P006: the platform drops oversized ``parameters`` without an error, which made
    the workflow fall back to placeholder identifiers.  Two guard lines keep the
    request inside the tested-safe region: past the hard limit the big
    ``uploaded_file_context`` bodies degrade to reference-only entries; past the
    warn line the truncation is recorded as a warning.
    """
    request_json = agent_request.model_dump_json()
    size_bytes = _utf8_size(request_json)
    if size_bytes > REQUEST_JSON_HARD_LIMIT_BYTES and payload_json.get("uploaded_file_context"):
        degraded = _reference_only_uploaded_context(payload_json["uploaded_file_context"])
        payload_json["uploaded_file_context"] = degraded
        agent_request = agent_request.model_copy(update={"payload": payload_json})
        request_json = agent_request.model_dump_json()
        logger.warning(
            "AG01 request_json %s B exceeds hard limit %s B; uploaded_file_context degraded to "
            "reference-only for %s file(s).",
            size_bytes,
            REQUEST_JSON_HARD_LIMIT_BYTES,
            len(degraded),
        )
        size_bytes = _utf8_size(request_json)
    if size_bytes > REQUEST_JSON_WARN_BYTES:
        logger.warning(
            "AG01 request_json %s B exceeds warn line %s B; uploaded conversation context was "
            "bounded to a %s B excerpt budget.",
            size_bytes,
            REQUEST_JSON_WARN_BYTES,
            UPLOAD_CONTEXT_BUDGET_BYTES,
        )
    return agent_request, request_json


def _reference_only_uploaded_context(items: list) -> list[dict]:
    """Drop parsed bodies entirely, keeping only transport identity plus parse status (P006 fallback)."""
    references: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        references.append(
            {
                "file_id": item.get("file_id"),
                "name": item.get("name"),
                "mime_type": item.get("mime_type"),
                "parse_status": item.get("parse_status"),
            }
        )
    return references


def _utf8_size(text: str) -> int:
    """Measure the exact transport footprint of one JSON string."""
    return len(text.encode("utf-8"))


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
    """Keep only bounded server parse projections belonging to transmitted files.

    P006: the projection is now genuinely bounded.  The previous implementation
    forwarded ``parsed`` verbatim, which pushed the serialized request far past
    the platform parameter limit.  Filtering (ownership, dedup) is unchanged;
    the surviving projections then pass through the shared byte budget.
    """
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
    return bound_uploaded_file_context(safe_items)


def bound_uploaded_file_context(items: list) -> list[dict]:
    """Apply the shared upload-context budget to already-filtered file projections.

    Head-first policy: each file keeps its leading excerpts (title, abstract and
    introduction carry the highest information density for literature analysis),
    so a file that is cut loses its tail rather than its head — no uniform
    sampling.  Files reached after the shared budget is exhausted keep a single
    short head excerpt so the workflow still knows the document was supplied.

    Shared by the AG01 preparation path and the direct project-chat path so the
    two construction sites can never diverge.
    """
    budget = {"remaining": UPLOAD_CONTEXT_BUDGET_BYTES}
    bounded: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        parsed = item.get("parsed")
        bounded_item = dict(item)
        bounded_item["parsed"] = _bound_parsed_projection(
            parsed if isinstance(parsed, dict) else {}, budget
        )
        bounded.append(bounded_item)
    return bounded


def _bound_parsed_projection(parsed: dict, budget: dict[str, int]) -> dict:
    """Bound one file's parse projection against the shared remaining byte budget.

    Only the ``excerpts`` text bodies are subject to the budget.  Other parse
    structures (for example CSV ``tables``) are carried through unchanged so the
    specialist agents keep their non-PDF context; anything still oversized after
    bounding is caught by the request size guard instead.
    """
    if not isinstance(parsed, dict):
        return {}
    raw_excerpts = parsed.get("excerpts")
    if not isinstance(raw_excerpts, list):
        # No text excerpts to bound (e.g. a table parse): keep the structure as is.
        return dict(parsed)
    bounded = dict(parsed)
    excerpts: list[dict] = []
    truncated = bool(parsed.get("truncated"))
    stopped = False
    for excerpt in raw_excerpts:
        if not isinstance(excerpt, dict):
            continue
        text = excerpt.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        if stopped or budget["remaining"] <= 0:
            stopped = True
            break
        text, cut_by_chars = _cap_text_by_chars(text, UPLOAD_CONTEXT_MAX_EXCERPT_CHARS)
        text, cut_by_budget = _cap_text_by_bytes(text, budget["remaining"])
        if not text.strip():
            # The remaining budget cannot hold any usable text: stop appending.
            truncated = True
            stopped = True
            break
        excerpts.append({"page": excerpt.get("page"), "text": text})
        budget["remaining"] -= _utf8_size(text)
        if cut_by_chars or cut_by_budget:
            truncated = True
        if cut_by_budget:
            stopped = True
            break
    if not excerpts and raw_excerpts:
        # Budget already spent for this file: keep one short head excerpt so the
        # workflow can still see which document was provided.
        fallback = _head_excerpt_summary(raw_excerpts)
        if fallback is not None:
            excerpts.append(fallback)
            truncated = True
    elif len(excerpts) < len(raw_excerpts):
        truncated = True
    bounded["excerpts"] = excerpts
    bounded["truncated"] = truncated
    return bounded


def _cap_text_by_chars(text: str, max_chars: int) -> tuple[str, bool]:
    """Cap one excerpt at the per-excerpt character limit."""
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True


def _cap_text_by_bytes(text: str, max_bytes: int) -> tuple[str, bool]:
    """Cap one excerpt so its UTF-8 encoding fits ``max_bytes`` without splitting a code point."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    return encoded[:max_bytes].decode("utf-8", "ignore"), True


def _head_excerpt_summary(raw_excerpts: list) -> dict | None:
    """Return one short head excerpt for a file that could not receive any budget."""
    for excerpt in raw_excerpts:
        if not isinstance(excerpt, dict):
            continue
        text = excerpt.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        capped, _ = _cap_text_by_chars(text, UPLOAD_CONTEXT_FALLBACK_CHARS)
        return {"page": excerpt.get("page"), "text": capped}
    return None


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
