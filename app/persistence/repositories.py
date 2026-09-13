"""Synchronous ProjectMemory project lifecycle repository without business services."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ids import (
    generate_chat_id,
    generate_message_id,
    generate_project_id,
    generate_run_id,
    generate_task_id,
    generate_version_record_id,
    generate_request_id,
    generate_trace_id,
)
from app.persistence.models import (
    AgentRun,
    AgentTask,
    AgentTrace,
    Chat,
    ChatMessage,
    PendingUpdate,
    Project,
    ProjectFile,
    ProjectObject,
    SessionState,
    utc_now,
)
from app.schemas.agent import AgentRequest, AgentResponse
from app.schemas.common import ErrorItem, MemoryUpdate
from app.schemas.enums import ProjectStage
from app.schemas.project import (
    AgentExecutionContext,
    EvidenceGraph,
    ProjectContextSnapshot,
    ProjectProfileUpdate,
    ProjectPrivacy,
    ResearchProjectContext,
    SelectedObjectRefs,
    VersionRecord,
)


DEFAULT_PRIVACY = {
    "contains_sensitive_data": False,
    "deidentification_confirmed": True,
    "blocked_fields": [],
}

# P044：ProjectMemory 集合中文名（"已确认知识"列表可读化）。
MEMORY_COLLECTION_LABELS = {
    "candidate_innovations": "候选创新",
    "research_questions": "研究问题",
    "hypotheses": "研究假设",
    "experiment_plans": "实验方案",
    "evaluation_metrics": "评价指标",
    "results": "结果记录",
    "conclusions": "结论",
    "academic_materials": "学术材料",
}

# P045：版本变更类型 / 来源 Agent / 项目资料字段的中文名。
VERSION_CHANGE_TYPE_LABELS = {
    "append_batch": "批量确认建议",
    "update_project_profile": "更新项目资料",
    "deprecate_object": "作废对象",
    "deprecate_batch": "批量作废对象",
    "confirm_pending_update": "确认建议",
    "update_project": "更新项目",
    "create_project": "创建项目",
}

SOURCE_AGENT_LABELS = {
    "AG01_ResearchInsight": "AG01 研究洞察",
    "AG02_ExperimentDesign": "AG02 实验设计",
    "AG03_ResultValidation": "AG03 结果验证",
    "AG04_AcademicOutput": "AG04 学术产出",
    "AG00_ZhiYan_Main": "AG00 智研主控",
    "用户": "用户",
}

PROJECT_FIELD_LABELS = {
    "research_topic": "研究主题",
    "research_background": "研究背景",
    "research_objective": "研究目标",
    "research_constraints": "研究约束",
    "name": "项目名称",
    "description": "项目描述",
}

# P044：对象内容摘要的字段优先级（取第一个非空字符串）。
_MEMORY_SUMMARY_FIELDS = (
    "display_label", "title", "proposal", "statement", "claim", "question", "name", "display_name", "summary",
)


def _memory_object_summary(object_json: Any, limit: int = 60) -> str:
    """P044：按优先级从 object_json 抽取内容摘要并截断（不暴露原始 JSON 结构）。"""
    if not isinstance(object_json, dict):
        return ""
    for key in _MEMORY_SUMMARY_FIELDS:
        value = object_json.get(key)
        if isinstance(value, str) and value.strip():
            text = " ".join(value.split())
            return text if len(text) <= limit else text[: limit - 1] + "…"
    return ""


def _version_change_type_label(change_type: str) -> str:
    """P045：变更类型中文化；append_<collection> 动态拼集合名，未知值回退原文。"""
    if change_type in VERSION_CHANGE_TYPE_LABELS:
        return VERSION_CHANGE_TYPE_LABELS[change_type]
    if change_type.startswith("append_"):
        collection = change_type[len("append_"):]
        return f"确认建议（{MEMORY_COLLECTION_LABELS.get(collection, collection)}）"
    return change_type or "未知变更"


def _bounded_display_list(
    value: Any,
    limit: int,
    text_limit: int,
    allowed_keys: set[str],
) -> list[dict[str, Any]]:
    """Copy a bounded, JSON-only display projection without retaining transport payloads."""
    if not isinstance(value, list):
        return []
    copied: list[dict[str, Any]] = []
    for item in value[:limit]:
        if not isinstance(item, dict):
            continue
        projected: dict[str, Any] = {}
        for key, field in item.items():
            if not isinstance(key, str) or key not in allowed_keys:
                continue
            if isinstance(field, str):
                projected[key] = field[:text_limit]
            elif isinstance(field, (int, float, bool, type(None))):
                projected[key] = field
            elif isinstance(field, list) and all(isinstance(entry, str) for entry in field[:32]):
                projected[key] = [entry[:text_limit] for entry in field[:32]]
            elif isinstance(field, dict):
                projected[key] = _bounded_display_dict(field, text_limit)
        copied.append(projected)
    return copied


def _bounded_display_dict(value: dict[str, Any], text_limit: int, depth: int = 0) -> dict[str, Any]:
    if depth >= 5:
        return {}
    projected: dict[str, Any] = {}
    for key, field in list(value.items())[:80]:
        if not isinstance(key, str):
            continue
        if isinstance(field, str):
            projected[key] = field[:text_limit]
        elif isinstance(field, (int, float, bool, type(None))):
            projected[key] = field
        elif isinstance(field, list):
            projected[key] = [
                _bounded_display_dict(entry, text_limit, depth + 1) if isinstance(entry, dict)
                else entry[:text_limit] if isinstance(entry, str)
                else entry
                for entry in field[:40]
                if isinstance(entry, (dict, str, int, float, bool, type(None)))
            ]
        elif isinstance(field, dict):
            projected[key] = _bounded_display_dict(field, text_limit, depth + 1)
    return projected


def _bounded_task_state(value: Any, agent_key: str) -> dict[str, Any]:
    """Keep only the local readiness fields needed by a future user message."""
    if not isinstance(value, dict):
        value = {}
    fields = value.get("fields")
    allowed_fields = {
        "research_topic", "research_scope", "source_scope", "research_question", "dataset_conditions",
        "baselines", "metrics", "resource_constraints", "analysis_mode", "experiment_plan", "hypothesis",
        "structured_results", "target_material_type", "selected_collections", "attachment_names",
    }
    clean_fields = {
        key: _bounded_display_dict({key: field}, 8000).get(key)
        for key, field in (fields.items() if isinstance(fields, dict) else [])
        if isinstance(key, str) and key in allowed_fields
    }
    pending = value.get("pending_fields")
    return {
        "schema_version": 1,
        "agent_key": agent_key,
        "status": str(value.get("status") or "draft")[:32],
        "fields": clean_fields,
        "pending_fields": [str(item)[:128] for item in pending[:20]] if isinstance(pending, list) else [],
        "last_user_message": str(value.get("last_user_message") or "")[:4000],
    }


class ProjectNotFoundError(LookupError):
    """Raised when a ProjectMemory operation requires an existing project."""


class ProjectVersionConflictError(ValueError):
    """Raised when a MemoryUpdate was created against a different project version."""


class InvalidContextSelectionError(ValueError):
    """Raised when a browser-selected ProjectMemory reference is not usable."""


class DuplicatePendingUpdateError(ValueError):
    """Raised when staging would duplicate an existing or in-batch update ID."""


class PendingUpdateNotFoundError(LookupError):
    """Raised when a pending update does not belong to the requested project."""


class PendingUpdateDecisionStateError(ValueError):
    """Raised when an already decided update is submitted for another decision."""


class UnsupportedMemoryUpdateError(ValueError):
    """Raised for operations or target collections outside this single-append scope."""


class TargetObjectMismatchError(ValueError):
    """Raised when target_object_id differs from the required ID inside new_value."""


class DuplicateProjectObjectError(ValueError):
    """Raised when confirmation would overwrite an existing formal project object."""


class ObjectNotFoundError(LookupError):
    """Raised when a formal object ID does not exist within the given project."""


@dataclass(frozen=True)
class PendingUpdateRecord:
    """Internal read DTO for a pending update; not a public transport contract."""

    update_id: str
    project_id: str
    base_project_version: int
    request_id: str | None
    trace_id: str | None
    source_agent: str
    memory_update: MemoryUpdate
    processing_status: str
    processed_at: datetime | None
    processed_by: str | None
    processing_note: str | None
    created_at: datetime


@dataclass(frozen=True)
class AgentTraceRecord:
    """Detached, sanitized audit record written only by AG00 orchestration."""

    trace_id: str
    project_id: str | None
    request_id: str | None
    response_id: str | None
    agent_id: str
    agent_version: str | None
    task_type: str | None
    call_status: str
    request_json: dict[str, Any] | None
    response_json: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class FormalProjectObject:
    """Internal, detached representation of one stored formal project object."""

    object_id: str
    object_collection: str
    object_type: str
    object_status: str
    confirmation_status: str
    object_version: int
    content_nature: str | None
    source_agent: str | None
    source_agent_version: str | None
    schema_version: str
    created_at: datetime
    updated_at: datetime
    object_json: dict[str, Any]


@dataclass(frozen=True)
class ProjectFileRecord:
    file_id: str
    project_id: str
    original_name: str
    storage_name: str
    mime_type: str
    byte_size: int
    sha256: str
    purpose: str
    parse_status: str
    parse_error: str | None
    parsed_json: dict[str, Any]
    uploaded_at: datetime


@dataclass(frozen=True)
class WorkspaceTask:
    """Safe task projection for the browser workspace."""

    task_id: str
    project_id: str
    agent_key: str
    task_prompt: str
    context_refs: list[str]
    source_task_id: str | None
    status: str
    result_summary: str | None
    result: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ChatRecord:
    """Detached persistent Chat projection shared by project and non-project UI."""

    chat_id: str
    owner_user_id: int
    project_id: str | None
    agent_key: str
    title: str
    status: str
    legacy_task_id: str | None
    task_state: dict[str, Any]
    task_state_version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ChatMessageRecord:
    """Detached safe transcript item."""

    message_id: str
    chat_id: str
    sequence_no: int
    role: str
    content: str
    source_type: str
    display_result: dict[str, Any] | None
    agent_run_id: str | None
    created_at: datetime


@dataclass(frozen=True)
class AgentRunRecord:
    """Detached execution record containing only correlation and safe summary data."""

    run_id: str
    chat_id: str
    project_id: str | None
    agent_key: str
    execution_target: str
    execution_mode: str
    user_query: str
    context_refs: list[str]
    request_snapshot: dict[str, Any] | None
    retry_of_run_id: str | None
    attempt_no: int
    request_id: str | None
    trace_id: str | None
    status: str
    result_summary: str | None
    failure_category: str | None
    http_status: int | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ProjectReview:
    """Internal read-only project review derived solely from persisted records."""

    project_id: str
    project_version: int
    project_stage: str
    project_status: str
    project_name: str
    research_topic: str | None
    updated_at: datetime
    formal_object_count: int
    object_counts_by_collection: dict[str, int]
    object_counts_by_object_status: dict[str, int]
    object_counts_by_confirmation_status: dict[str, int]
    pending_update_count: int
    latest_version_record: VersionRecord | None


@dataclass(frozen=True)
class ProjectProfileUpdateResult:
    """Internal outcome distinguishing an applied profile change from a version-preserving no-op."""

    project_context: ResearchProjectContext
    applied: bool
    changed_fields: tuple[str, ...]
    version_record: VersionRecord | None


class ProjectMemoryRepository:
    """Operate only on projects; transaction completion remains the caller's decision."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_project(
        self,
        *,
        project_name: str,
        owner_display_name: str,
        research_domain: list[str] | None = None,
        project_stage: ProjectStage | str = ProjectStage.NEW,
        research_topic: str | None = None,
        research_background: str | None = None,
        research_objective: str | None = None,
        research_constraints: list[str] | None = None,
        privacy: dict[str, Any] | None = None,
        project_id: str | None = None,
        owner_user_id: int | None = None,
    ) -> ResearchProjectContext:
        """Add a new project row and flush it without committing the Session."""
        normalized_stage = ProjectStage(project_stage).value
        project = Project(
            project_id=project_id or generate_project_id(),
            owner_user_id=owner_user_id,
            project_version=1,
            project_name=project_name,
            owner_display_name=owner_display_name,
            research_domain_json=list(research_domain or []),
            project_stage=normalized_stage,
            project_status="active",
            research_topic=research_topic,
            research_background=research_background,
            research_objective=research_objective,
            research_constraints_json=list(research_constraints or []),
            privacy_json={**DEFAULT_PRIVACY, **(privacy or {})},
        )
        self._session.add(project)
        self._session.flush()
        return self._to_context(project)

    def list_project_summaries(self, owner_user_id: int) -> list[dict[str, str | int | None]]:
        owner_filter = (
            Project.owner_user_id.is_(None) if owner_user_id <= 0 else Project.owner_user_id == owner_user_id
        )
        projects = self._session.scalars(select(Project).where(owner_filter).order_by(Project.updated_at.desc())).all()
        return [self.get_project_summary(project.project_id) for project in projects]

    def get_project_context(self, project_id: str) -> ResearchProjectContext | None:
        """Return the full section-15 context with no project-object reads in P2-2."""
        project = self._session.get(Project, project_id)
        return self._to_context(project) if project is not None else None

    def get_project_summary(self, project_id: str) -> dict[str, str | int | None] | None:
        """Return only the safe project header needed for listings or selection."""
        project = self._session.get(Project, project_id)
        if project is None:
            return None
        return {
            "project_id": project.project_id,
            "project_version": project.project_version,
            "project_stage": project.project_stage,
            "project_status": project.project_status,
            "project_name": project.project_name,
            "research_topic": project.research_topic,
            "updated_at": project.updated_at.isoformat(),
        }

    def list_workspace_tasks(self, project_id: str, user_id: int, limit: int = 50) -> list[WorkspaceTask] | None:
        """List persisted task cards for one owned project, newest first."""
        owner_filter = Project.owner_user_id.is_(None) if user_id <= 0 else Project.owner_user_id == user_id
        if self._session.scalar(select(Project.project_id).where(Project.project_id == project_id, owner_filter)) is None:
            return None
        statement = (
            select(AgentTask)
            .where(AgentTask.project_id == project_id, AgentTask.user_id == user_id)
            .order_by(AgentTask.created_at.desc(), AgentTask.task_id.desc())
            .limit(max(1, min(limit, 100)))
        )
        return [self._to_workspace_task(record) for record in self._session.scalars(statement)]

    def create_workspace_task(
        self, project_id: str, user_id: int, agent_key: str, task_prompt: str,
        context_refs: list[str], source_task_id: str | None = None,
    ) -> WorkspaceTask:
        """Create a draft task card after ownership and context-reference checks."""
        owner_filter = Project.owner_user_id.is_(None) if user_id <= 0 else Project.owner_user_id == user_id
        project = self._session.scalar(select(Project).where(Project.project_id == project_id, owner_filter))
        if project is None:
            raise ProjectNotFoundError("Owned project was not found.")
        allowed_agents = {"ag01", "ag02", "ag03", "ag04"}
        if agent_key not in allowed_agents:
            raise ValueError("Unsupported Agent key.")
        if source_task_id is not None:
            source = self._session.scalar(select(AgentTask).where(AgentTask.task_id == source_task_id, AgentTask.project_id == project_id, AgentTask.user_id == user_id))
            if source is None:
                raise ValueError("Source task was not found.")
        record = AgentTask(
            task_id=generate_task_id(), project_id=project_id, user_id=user_id,
            agent_key=agent_key, task_prompt=task_prompt.strip(),
            context_refs_json=list(dict.fromkeys(context_refs)), source_task_id=source_task_id,
            status="draft", result_summary=None, result_json=None,
        )
        self._session.add(record)
        self._session.flush()
        return self._to_workspace_task(record)

    def update_workspace_task_result(self, task_id: str, project_id: str, user_id: int, result: dict[str, Any]) -> WorkspaceTask | None:
        """Store only a safe result projection on an existing task card."""
        record = self._session.scalar(select(AgentTask).where(AgentTask.task_id == task_id, AgentTask.project_id == project_id, AgentTask.user_id == user_id))
        if record is None:
            return None
        record.status = str(result.get("response_status") or result.get("call_state") or "not_called")
        record.result_summary = str(result.get("summary_text") or "")[:20000] or None
        existing_messages = (record.result_json or {}).get("chat_messages", [])
        record.result_json = self._safe_workspace_result(result)
        if isinstance(existing_messages, list):
            record.result_json["chat_messages"] = existing_messages
        self._session.flush()
        return self._to_workspace_task(record)

    def list_workspace_chat_messages(self, task_id: str, project_id: str, user_id: int) -> list[dict[str, Any]] | None:
        """Return the persisted user-visible transcript for one owned workspace Chat."""
        record = self._session.scalar(select(AgentTask).where(AgentTask.task_id == task_id, AgentTask.project_id == project_id, AgentTask.user_id == user_id))
        if record is None:
            return None
        messages = (record.result_json or {}).get("chat_messages", [])
        if not isinstance(messages, list):
            return []
        safe_messages: list[dict[str, Any]] = []
        for item in messages:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"} or not isinstance(item.get("content"), str):
                continue
            message: dict[str, Any] = {"role": str(item["role"]), "content": str(item["content"])}
            if isinstance(item.get("display_result"), dict):
                message["display_result"] = self._safe_workspace_result(item["display_result"])
            # P027：随消息持久化的附件元数据，供终态/历史渲染附件卡片。
            if isinstance(item.get("attachments"), list) and item["attachments"]:
                message["attachments"] = [
                    {"name": str(entry.get("name") or "附件")}
                    for entry in item["attachments"]
                    if isinstance(entry, dict)
                ]
            safe_messages.append(message)
        return safe_messages

    def append_workspace_chat_message(
        self,
        task_id: str,
        project_id: str,
        user_id: int,
        role: str,
        content: str,
        display_result: dict[str, Any] | None = None,
        attachments: Sequence[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]] | None:
        """Append one user-visible message without overwriting the Agent result projection."""
        record = self._session.scalar(select(AgentTask).where(AgentTask.task_id == task_id, AgentTask.project_id == project_id, AgentTask.user_id == user_id))
        if record is None:
            return None
        result = dict(record.result_json or {})
        existing_messages = result.get("chat_messages", [])
        messages = list(existing_messages) if isinstance(existing_messages, list) else []
        message: dict[str, Any] = {"role": role, "content": content}
        if role == "assistant" and isinstance(display_result, dict):
            message["display_result"] = self._safe_workspace_result(display_result)
        # P027：持久化用户消息随行的附件元数据（仅名称），供终态/历史渲染附件卡片。
        if role == "user" and attachments:
            message["attachments"] = [
                {"name": str(entry.get("name") or entry.get("file_name") or "附件")}
                for entry in attachments
                if isinstance(entry, dict)
            ]
        messages.append(message)
        result["chat_messages"] = messages[-200:]
        record.result_json = result
        return self.list_workspace_chat_messages(task_id, project_id, user_id)

    def list_chats(
        self,
        owner_user_id: int,
        *,
        project_id: str | None = None,
        include_all_projects: bool = True,
        limit: int = 100,
    ) -> list[ChatRecord]:
        """List owned conversations without exposing another user's records."""
        statement = select(Chat).where(Chat.owner_user_id == owner_user_id, Chat.status == "active")
        if not include_all_projects:
            statement = statement.where(
                Chat.project_id.is_(None) if project_id is None else Chat.project_id == project_id
            )
        statement = statement.order_by(Chat.updated_at.desc(), Chat.chat_id.desc()).limit(
            max(1, min(limit, 200))
        )
        return [self._to_chat(record) for record in self._session.scalars(statement)]

    def get_chat(self, chat_id: str, owner_user_id: int) -> ChatRecord | None:
        record = self._owned_chat(chat_id, owner_user_id)
        return self._to_chat(record) if record is not None else None

    def create_chat(
        self,
        owner_user_id: int,
        agent_key: str,
        *,
        project_id: str | None,
        title: str,
    ) -> ChatRecord:
        """Create one server-side Chat for either project or independent use."""
        if agent_key not in {"ag01", "ag02", "ag03", "ag04"}:
            raise ValueError("Unsupported Agent key.")
        normalized_title = title.strip()[:12]
        if not normalized_title:
            normalized_title = agent_key.upper()
        if project_id is not None:
            owned_project = self._session.scalar(
                select(Project.project_id).where(
                    Project.project_id == project_id,
                    Project.owner_user_id == owner_user_id,
                )
            )
            if owned_project is None:
                raise ProjectNotFoundError("Owned project was not found.")
        record = Chat(
            chat_id=generate_chat_id(),
            owner_user_id=owner_user_id,
            project_id=project_id,
            agent_key=agent_key,
            title=normalized_title,
            status="active",
            task_state_json={"schema_version": 1, "agent_key": agent_key, "status": "draft", "fields": {}, "pending_fields": []},
            task_state_version=1,
        )
        self._session.add(record)
        self._session.flush()
        return self._to_chat(record)

    def update_chat_task_state(
        self,
        chat_id: str,
        owner_user_id: int,
        task_state: dict[str, Any],
    ) -> ChatRecord | None:
        """Persist the bounded local readiness state for one owned specialist Chat."""
        record = self._owned_chat(chat_id, owner_user_id)
        if record is None:
            return None
        if not isinstance(task_state, dict):
            raise ValueError("task_state must be an object.")
        record.task_state_json = _bounded_task_state(task_state, record.agent_key)
        record.task_state_version = max(int(record.task_state_version or 1), 1)
        record.updated_at = utc_now()
        self._session.flush()
        return self._to_chat(record)

    def update_chat_title(self, chat_id: str, owner_user_id: int, title: str) -> ChatRecord | None:
        record = self._owned_chat(chat_id, owner_user_id)
        if record is None:
            return None
        normalized = title.strip()[:12]
        if not normalized:
            raise ValueError("Chat title must not be blank.")
        record.title = normalized
        record.updated_at = utc_now()
        self._session.flush()
        return self._to_chat(record)

    def delete_chat(self, chat_id: str, owner_user_id: int) -> bool:
        record = self._owned_chat(chat_id, owner_user_id)
        if record is None:
            return False
        self._session.delete(record)
        self._session.flush()
        return True

    def list_chat_messages(self, chat_id: str, owner_user_id: int) -> list[ChatMessageRecord] | None:
        chat = self._owned_chat(chat_id, owner_user_id)
        if chat is None:
            return None
        statement = (
            select(ChatMessage)
            .where(ChatMessage.chat_id == chat_id)
            .order_by(ChatMessage.sequence_no.asc())
        )
        records = list(self._session.scalars(statement))
        if not records and chat.legacy_task_id:
            self._copy_legacy_messages(chat)
            records = list(self._session.scalars(statement))
        return [self._to_chat_message(record) for record in records]

    def append_chat_message(
        self,
        chat_id: str,
        owner_user_id: int,
        *,
        role: str,
        content: str,
        source_type: str,
        display_result: dict[str, Any] | None = None,
        agent_run_id: str | None = None,
    ) -> ChatMessageRecord | None:
        """Append one allow-listed message and advance the Chat activity timestamp."""
        chat = self._owned_chat(chat_id, owner_user_id)
        if chat is None:
            return None
        if role not in {"user", "assistant"}:
            raise ValueError("Unsupported message role.")
        allowed_sources = {"user", "ag01", "ag02", "ag03", "ag04", "spark"}
        if source_type not in allowed_sources:
            raise ValueError("Unsupported message source.")
        if role == "user" and source_type != "user":
            raise ValueError("User messages must use source_type='user'.")
        if role == "assistant" and source_type == "user":
            raise ValueError("Assistant messages require an Agent or Spark source.")
        normalized_content = content.strip()
        if not normalized_content:
            raise ValueError("Message content must not be blank.")
        if agent_run_id is not None:
            run = self._session.scalar(
                select(AgentRun.run_id).where(
                    AgentRun.run_id == agent_run_id,
                    AgentRun.chat_id == chat_id,
                )
            )
            if run is None:
                raise ValueError("Agent run does not belong to the Chat.")
        sequence_no = int(
            self._session.scalar(
                select(func.coalesce(func.max(ChatMessage.sequence_no), 0)).where(
                    ChatMessage.chat_id == chat_id
                )
            )
            or 0
        ) + 1
        record = ChatMessage(
            message_id=generate_message_id(),
            chat_id=chat_id,
            sequence_no=sequence_no,
            role=role,
            content=normalized_content[:120000],
            source_type=source_type,
            display_result_json=(
                # P027：user 消息也允许携带展示载荷（附件元数据），供历史渲染附件卡片。
                self._safe_workspace_result(display_result)
                if isinstance(display_result, dict)
                else None
            ),
            agent_run_id=agent_run_id,
        )
        chat.updated_at = utc_now()
        self._session.add(record)
        self._session.flush()
        return self._to_chat_message(record)

    def create_agent_run(
        self,
        chat_id: str,
        owner_user_id: int,
        *,
        execution_target: str,
        execution_mode: str,
        user_query: str,
        context_refs: Sequence[str],
    ) -> AgentRunRecord | None:
        chat = self._owned_chat(chat_id, owner_user_id)
        if chat is None:
            return None
        if execution_target not in {"specialist", "spark"}:
            raise ValueError("Unsupported execution target.")
        if execution_mode not in {"direct", "project_context", "linked_pipeline"}:
            raise ValueError("Unsupported execution mode.")
        record = AgentRun(
            run_id=generate_run_id(),
            chat_id=chat.chat_id,
            project_id=chat.project_id,
            agent_key=chat.agent_key,
            execution_target=execution_target,
            execution_mode=execution_mode,
            user_query=user_query.strip()[:20000],
            context_refs_json=list(dict.fromkeys(context_refs)),
            status="queued",
        )
        self._session.add(record)
        self._session.flush()
        return self._to_agent_run(record)

    def store_agent_run_request(self, run_id: str, owner_user_id: int, request_snapshot: dict[str, Any]) -> AgentRunRecord | None:
        record = self._owned_agent_run(run_id, owner_user_id)
        if record is None:
            return None
        record.request_snapshot_json = deepcopy(request_snapshot)
        record.request_id = str(request_snapshot.get("request_id") or "") or None
        record.trace_id = str(request_snapshot.get("trace_id") or "") or None
        self._session.flush()
        return self._to_agent_run(record)

    def start_agent_run(self, run_id: str, owner_user_id: int) -> AgentRunRecord | None:
        record = self._owned_agent_run(run_id, owner_user_id)
        if record is None or record.status != "queued":
            return self._to_agent_run(record) if record is not None else None
        record.status = "running"
        record.started_at = utc_now()
        record.updated_at = record.started_at
        self._session.flush()
        return self._to_agent_run(record)

    def retry_agent_run(self, run_id: str, owner_user_id: int) -> AgentRunRecord | None:
        source = self._owned_agent_run(run_id, owner_user_id)
        if source is None:
            return None
        # F4：need_user_input 也可重试——其 request_snapshot_json 保存的是部分输入快照
        # （partial_input），由调用方（chat 重试端点）识别并重新走"准备 + 执行"链路。
        if source.status not in {"failed", "cancelled", "need_user_input"} or not isinstance(source.request_snapshot_json, dict):
            raise ValueError("run_is_not_retryable")
        request_snapshot = deepcopy(source.request_snapshot_json)
        # A retry is a new external execution and therefore needs fresh
        # correlation IDs. Reusing the original trace ID would collide with
        # the unique AgentTrace primary key after the provider returns.
        request_snapshot["request_id"] = generate_request_id()
        request_snapshot["trace_id"] = generate_trace_id()
        record = AgentRun(
            run_id=generate_run_id(), chat_id=source.chat_id, project_id=source.project_id,
            agent_key=source.agent_key, execution_target=source.execution_target,
            execution_mode=source.execution_mode, user_query=source.user_query,
            context_refs_json=list(source.context_refs_json or []),
            request_snapshot_json=request_snapshot,
            retry_of_run_id=source.run_id, attempt_no=source.attempt_no + 1, status="queued",
        )
        self._session.add(record)
        self._session.flush()
        return self._to_agent_run(record)

    def get_object_for_inspection(self, project_id: str, object_id: str) -> dict[str, Any] | None:
        """F3：Return one object in any status for the evidence panel (no confirmation gating)."""
        record = self._session.scalar(
            select(ProjectObject).where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_id == object_id,
                ProjectObject.object_collection != "version_history",
            )
        )
        if record is None:
            return None
        return {
            "object_id": record.object_id,
            "object_collection": record.object_collection,
            "object_type": record.object_type,
            "object_status": record.object_status,
            "confirmation_status": record.confirmation_status,
            "object_json": deepcopy(record.object_json) if isinstance(record.object_json, dict) else {},
        }

    def get_assistant_payload_by_run(self, run_id: str, owner_user_id: int) -> dict[str, Any] | None:
        """F2：Return the persisted assistant display_result (artifacts payload) of one owned run."""
        statement = (
            select(ChatMessage)
            .join(Chat, Chat.chat_id == ChatMessage.chat_id)
            .where(
                ChatMessage.agent_run_id == run_id,
                ChatMessage.role == "assistant",
                Chat.owner_user_id == owner_user_id,
            )
            .order_by(ChatMessage.sequence_no.desc())
            .limit(1)
        )
        record = self._session.scalar(statement)
        if record is None or not isinstance(record.display_result_json, dict):
            return None
        return record.display_result_json

    def complete_agent_run(
        self,
        run_id: str,
        owner_user_id: int,
        *,
        status: str,
        result_summary: str | None,
        request_id: str | None = None,
        trace_id: str | None = None,
        failure_category: str | None = None,
        http_status: int | None = None,
    ) -> AgentRunRecord | None:
        statement = (
            select(AgentRun)
            .join(Chat, Chat.chat_id == AgentRun.chat_id)
            .where(AgentRun.run_id == run_id, Chat.owner_user_id == owner_user_id)
        )
        record = self._session.scalar(statement)
        if record is None:
            return None
        if record.status == "cancelled":
            # P053：用户已取消的运行不接受完成覆盖——保留取消态，完成链据此抑制回填。
            self._session.flush()
            return self._to_agent_run(record)
        allowed_statuses = {
            "queued", "running", "success", "partial_success", "need_user_input",
            "blocked", "failed", "cancelled",
        }
        record.status = status if status in allowed_statuses else "failed"
        record.result_summary = result_summary[:20000] if result_summary else None
        record.request_id = request_id
        record.trace_id = trace_id
        record.failure_category = failure_category
        record.http_status = http_status
        record.completed_at = utc_now()
        record.updated_at = record.completed_at
        chat = self._session.get(Chat, record.chat_id)
        if chat is not None:
            chat.updated_at = record.completed_at
        self._session.flush()
        return self._to_agent_run(record)

    def cancel_agent_run(self, run_id: str, owner_user_id: int) -> AgentRunRecord | None:
        record = self._owned_agent_run(run_id, owner_user_id)
        if record is None:
            return None
        if record.status not in {"queued", "running"}:
            return self._to_agent_run(record)
        record.status = "cancelled"
        record.failure_category = "cancelled_by_user"
        record.completed_at = utc_now()
        record.updated_at = record.completed_at
        self._session.flush()
        return self._to_agent_run(record)

    def get_agent_run(self, run_id: str, owner_user_id: int) -> AgentRunRecord | None:
        record = self._owned_agent_run(run_id, owner_user_id)
        return self._to_agent_run(record) if record is not None else None

    def _owned_agent_run(self, run_id: str, owner_user_id: int) -> AgentRun | None:
        statement = (
            select(AgentRun)
            .join(Chat, Chat.chat_id == AgentRun.chat_id)
            .where(AgentRun.run_id == run_id, Chat.owner_user_id == owner_user_id)
        )
        return self._session.scalar(statement)

    def list_agent_runs(self, chat_id: str, owner_user_id: int, *, limit: int = 20) -> list[AgentRunRecord] | None:
        if self._owned_chat(chat_id, owner_user_id) is None:
            return None
        statement = (
            select(AgentRun)
            .where(AgentRun.chat_id == chat_id)
            .order_by(AgentRun.created_at.desc())
            .limit(max(1, min(limit, 100)))
        )
        return [self._to_agent_run(record) for record in self._session.scalars(statement)]

    def _owned_chat(self, chat_id: str, owner_user_id: int) -> Chat | None:
        return self._session.scalar(
            select(Chat).where(Chat.chat_id == chat_id, Chat.owner_user_id == owner_user_id)
        )

    def _copy_legacy_messages(self, chat: Chat) -> None:
        """Fallback for databases where an old task exists but its transcript was not copied."""
        if not chat.legacy_task_id:
            return
        task = self._session.get(AgentTask, chat.legacy_task_id)
        raw_messages = (task.result_json or {}).get("chat_messages", []) if task is not None else []
        if not isinstance(raw_messages, list):
            return
        for item in raw_messages:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                continue
            content = item.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            self.append_chat_message(
                chat.chat_id,
                chat.owner_user_id,
                role=item["role"],
                content=content,
                source_type="user" if item["role"] == "user" else chat.agent_key,
                display_result=item.get("display_result") if isinstance(item.get("display_result"), dict) else None,
            )

    @staticmethod
    def _safe_workspace_result(result: dict[str, Any]) -> dict[str, Any]:
        """Keep only browser-safe Agent result fields needed to rebuild a result card."""
        scalar_keys = (
            "agent_title", "summary_text", "response_status", "call_state", "failure_category", "artifact_count",
            "evidence_count", "memory_update_count", "new_pending_count", "http_status", "elapsed_ms",
        )
        safe = {key: result[key] for key in scalar_keys if key in result and isinstance(result[key], (str, int, float, bool, type(None)))}
        safe["artifacts"] = _bounded_display_list(
            result.get("artifacts"),
            12,
            30000,
            {"artifact_type", "title", "summary", "content", "structured_data"},
        )
        safe["evidence"] = _bounded_display_list(
            result.get("evidence"),
            12,
            8000,
            {
                "title", "authors", "year", "venue_or_publisher", "doi", "url", "section",
                "evidence_summary", "evidence_level", "verification_status", "access_status",
            },
        )
        safe["warnings"] = _bounded_display_list(
            result.get("warnings"),
            12,
            3000,
            {"warning_code", "message"},
        )
        safe["errors"] = _bounded_display_list(
            result.get("errors"),
            12,
            3000,
            {"error_code", "message", "field", "recoverable", "suggested_action"},
        )
        safe["questions"] = _bounded_display_list(
            result.get("questions"),
            12,
            3000,
            {"field", "label", "placeholder"},
        )
        return safe

    def list_memory_selection_items(self, project_id: str, user_id: int) -> list[dict[str, Any]] | None:
        """Return metadata-only selectable ProjectMemory items; never expose object_json."""
        owner_filter = Project.owner_user_id.is_(None) if user_id <= 0 else Project.owner_user_id == user_id
        project = self._session.scalar(select(Project).where(Project.project_id == project_id, owner_filter))
        if project is None:
            return None
        items: list[dict[str, Any]] = []
        if project.research_topic:
            items.append({"ref": "project-profile", "kind": "project_profile", "label": "项目基础资料", "detail": project.research_topic, "status": "confirmed"})
        if project.research_background:
            items.append({"ref": "project-background", "kind": "project_background", "label": "研究背景", "detail": "已填写，可作为任务背景", "status": "confirmed"})
        # Pending proposals are reviewed separately and must never become
        # selectable context before an explicit confirmation.
        statement = (
            select(ProjectObject)
            .where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection != "version_history",
                ProjectObject.confirmation_status.in_({"user_confirmed", "expert_confirmed"}),
                ProjectObject.object_status.in_({"user_confirmed", "expert_confirmed", "validated", "partially_supported"}),
            )
            .order_by(ProjectObject.created_at.asc(), ProjectObject.object_id.asc())
        )
        for record in self._session.scalars(statement):
            # P044：label 从"英文集合名 · 裸 ID"改为"中文集合名：内容摘要"，ID 移入 detail 尾部保留可溯源；
            # ref 必须保持 object_id（勾选/引用/作废链路依赖）。
            collection_label = MEMORY_COLLECTION_LABELS.get(record.object_collection, record.object_collection)
            summary = _memory_object_summary(record.object_json)
            label = f"{collection_label}：{summary}" if summary else collection_label
            detail = f"来源：{record.source_agent or '用户'}｜版本：{record.object_version}｜ID：{record.object_id}"
            items.append({"ref": record.object_id, "kind": record.object_collection, "label": label, "detail": detail, "status": record.confirmation_status})
        return items

    def deprecate_object(
        self,
        project_id: str,
        object_id: str,
        deprecated_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Mark one formal object deprecated, write a VersionRecord, and bump the project version.

        Idempotent: deprecating an already-deprecated object returns the current
        state without writing another version record or bumping the version.
        Deprecated objects disappear from ``list_memory_selection_items`` because
        their status leaves the selectable whitelist, while version history and
        existing audit records remain untouched.
        """
        project = self._require_project(project_id)
        record = self._session.scalar(
            select(ProjectObject).where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_id == object_id,
                ProjectObject.object_collection != "version_history",
            )
        )
        if record is None:
            raise ObjectNotFoundError(f"Project object does not exist: {object_id}")
        if record.object_status == "deprecated":
            return {
                "object_id": record.object_id,
                "object_status": record.object_status,
                "project_version": project.project_version,
                "already_deprecated": True,
            }
        deprecated_at = utc_now()
        record.object_status = "deprecated"
        record.object_json = {**record.object_json, "object_status": "deprecated"}
        record.updated_at = deprecated_at
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        version_record_id = generate_version_record_id()
        version_record_json = {
            "version_record_id": version_record_id,
            "project_version": next_project_version,
            "previous_project_version": previous_project_version,
            "change_type": "deprecate_object",
            "changed_object_ids": [object_id],
            "change_summary": reason or "用户将已确认知识作废",
            "change_reason": "用户在 ProjectMemory 中作废该对象，可引用列表同步移除",
            "changed_by": deprecated_by,
            "source_agent": "用户",
            "confirmation_status": "user_confirmed",
            "created_at": deprecated_at.isoformat(),
        }
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent="用户",
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=version_record_json,
            created_at=deprecated_at,
            updated_at=deprecated_at,
        )
        project.project_version = next_project_version
        project.updated_at = deprecated_at
        self._session.add(version_record)
        self._session.flush()
        return {
            "object_id": record.object_id,
            "object_status": record.object_status,
            "project_version": next_project_version,
            "already_deprecated": False,
        }

    def deprecate_objects_batch(
        self,
        project_id: str,
        object_ids: Sequence[str],
        deprecated_by: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """P047：批量作废——仅写一条 VersionRecord 并使项目版本 +1（与批量确认粒度对齐）。

        已作废或不存在的对象计入 skipped；全部项都已作废时不写版本、不递增（幂等）。
        """
        project = self._require_project(project_id)
        unique_ids = list(dict.fromkeys(str(item) for item in object_ids if str(item).strip()))
        if not unique_ids:
            return {"deprecated": [], "skipped": [], "project_version": project.project_version}
        records = list(
            self._session.scalars(
                select(ProjectObject).where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_id.in_(unique_ids),
                    ProjectObject.object_collection != "version_history",
                )
            )
        )
        by_id = {record.object_id: record for record in records}
        deprecated_ids: list[str] = []
        skipped_ids: list[str] = []
        deprecated_at = utc_now()
        for object_id in unique_ids:
            record = by_id.get(object_id)
            if record is None or record.object_status == "deprecated":
                skipped_ids.append(object_id)
                continue
            record.object_status = "deprecated"
            record.object_json = {**record.object_json, "object_status": "deprecated"}
            record.updated_at = deprecated_at
            deprecated_ids.append(object_id)
        if not deprecated_ids:
            # 幂等：全部已作废时不产生新版本。
            return {"deprecated": [], "skipped": skipped_ids, "project_version": project.project_version, "already_deprecated": True}
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        version_record_id = generate_version_record_id()
        version_record_json = {
            "version_record_id": version_record_id,
            "project_version": next_project_version,
            "previous_project_version": previous_project_version,
            "change_type": "deprecate_object",
            "changed_object_ids": deprecated_ids,
            "change_summary": reason or f"用户批量作废 {len(deprecated_ids)} 个已确认知识对象",
            "change_reason": "用户在 ProjectMemory 中批量作废对象，可引用列表同步移除",
            "changed_by": deprecated_by,
            "source_agent": "用户",
            "confirmation_status": "user_confirmed",
            "created_at": deprecated_at.isoformat(),
        }
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent="用户",
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=version_record_json,
            created_at=deprecated_at,
            updated_at=deprecated_at,
        )
        project.project_version = next_project_version
        project.updated_at = deprecated_at
        self._session.add(version_record)
        self._session.flush()
        return {"deprecated": deprecated_ids, "skipped": skipped_ids, "project_version": next_project_version, "already_deprecated": False}

    def list_version_history_items(self, project_id: str, user_id: int) -> list[dict[str, Any]] | None:
        """Return safe, read-only audit entries for one owned project."""
        owner_filter = Project.owner_user_id.is_(None) if user_id <= 0 else Project.owner_user_id == user_id
        project = self._session.scalar(select(Project).where(Project.project_id == project_id, owner_filter))
        if project is None:
            return None
        statement = (
            select(ProjectObject)
            .where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection == "version_history",
            )
            .order_by(ProjectObject.created_at.desc(), ProjectObject.object_id.desc())
        )
        items: list[dict[str, Any]] = []
        for record in self._session.scalars(statement):
            version = VersionRecord.model_validate(record.object_json)
            changed_ids = list(version.changed_object_ids)
            items.append(
                {
                    "version_record_id": version.version_record_id,
                    "project_version": version.project_version,
                    "previous_project_version": version.previous_project_version,
                    "change_type": version.change_type,
                    # P045：可读化字段——变更类型 / 受影响对象 / 来源 Agent 的中文标签（原始值同步保留供审计）。
                    "change_type_label": _version_change_type_label(version.change_type),
                    "changed_object_labels": self._changed_object_labels(project_id, changed_ids),
                    "source_agent_label": SOURCE_AGENT_LABELS.get(version.source_agent, version.source_agent or "用户"),
                    "change_summary": version.change_summary,
                    "change_reason": version.change_reason,
                    "changed_object_ids": changed_ids,
                    "source_agent": version.source_agent,
                    "created_at": version.created_at.isoformat(),
                }
            )
        return items

    def _changed_object_labels(self, project_id: str, object_ids: Sequence[str]) -> str:
        """P045：把裸对象 ID 聚合为"候选创新 ×2、研究问题 ×1"式摘要（附各条摘要首 20 字）。"""
        if not object_ids:
            return ""
        records = list(
            self._session.scalars(
                select(ProjectObject).where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_id.in_(list(object_ids)),
                )
            )
        )
        by_id = {record.object_id: record for record in records}
        grouped: dict[str, list[str]] = {}
        for object_id in object_ids:
            record = by_id.get(object_id)
            collection = record.object_collection if record is not None else "未知类型"
            label = MEMORY_COLLECTION_LABELS.get(collection, collection)
            snippet = _memory_object_summary(record.object_json, limit=20) if record is not None else ""
            grouped.setdefault(label, []).append(snippet)
        parts: list[str] = []
        for label, snippets in grouped.items():
            detail = "、".join(item for item in snippets if item)
            parts.append(f"{label} ×{len(snippets)}" + (f"（{detail}）" if detail else ""))
        return "、".join(parts)

    def get_context_snapshot(self, project_id: str, context_refs: Sequence[str] | None = None) -> ProjectContextSnapshot | None:
        """Return a safe context snapshot, optionally narrowed to confirmed object refs."""
        project = self._session.get(Project, project_id)
        if project is None:
            return None
        selected_refs = list(dict.fromkeys(context_refs or []))
        object_refs = [ref for ref in selected_refs if not ref.startswith("project-")]
        relevant_objects: dict[str, list[dict[str, Any]]] = {}
        selected = SelectedObjectRefs()
        if object_refs:
            objects = self.get_objects_by_refs(project_id, object_refs)
            for item in objects:
                relevant_objects.setdefault(item.object_collection, []).append({
                    "object_id": item.object_id,
                    "object_type": item.object_type,
                    "object_status": item.object_status,
                    "confirmation_status": item.confirmation_status,
                    "object_version": item.object_version,
                    "source_agent": item.source_agent,
                })
            selected = self._selected_refs_from_objects(objects)
        return ProjectContextSnapshot(
            project_id=project.project_id,
            project_version=project.project_version,
            project_stage=project.project_stage,
            research_topic=project.research_topic,
            research_background_summary=project.research_background,
            selected_object_refs=selected,
            relevant_objects=relevant_objects,
            known_constraints=project.research_constraints_json,
            pending_confirmations=[],
        )

    def get_agent_execution_context(
        self, project_id: str, context_refs: Sequence[str] | None = None
    ) -> AgentExecutionContext | None:
        """Load authorized current object bodies for a single Agent invocation.

        Unlike ``get_context_snapshot``, this projection is never intended for
        browser rendering.  It includes only objects selected for this request,
        after the same project, confirmation, and status checks used by the
        snapshot path.
        """
        project = self._session.get(Project, project_id)
        if project is None:
            return None
        object_refs = [
            ref for ref in dict.fromkeys(context_refs or []) if not ref.startswith("project-")
        ]
        objects = self.get_objects_by_refs(project_id, object_refs) if object_refs else []
        relevant_objects: dict[str, list[dict[str, Any]]] = {}
        evidence_ids: list[str] = []
        for item in objects:
            body = self._execution_object_body(item)
            relevant_objects.setdefault(item.object_collection, []).append(body)
            if item.object_collection == "evidence":
                evidence_ids.append(item.object_id)
            for evidence_id in self._object_evidence_ids(body):
                if evidence_id not in evidence_ids:
                    evidence_ids.append(evidence_id)
        return AgentExecutionContext(
            project_id=project.project_id,
            project_version=project.project_version,
            selected_object_refs=self._selected_refs_from_objects(objects),
            relevant_objects=relevant_objects,
            source_object_ids=[item.object_id for item in objects],
            evidence_ids=evidence_ids,
        )

    def create_project_file(
        self,
        *,
        file_id: str,
        project_id: str,
        original_name: str,
        storage_name: str,
        mime_type: str,
        byte_size: int,
        sha256: str,
        purpose: str,
        parse_status: str,
        parse_error: str | None,
        parsed_json: dict[str, Any],
    ) -> ProjectFileRecord:
        self._require_project(project_id)
        record = ProjectFile(
            file_id=file_id,
            project_id=project_id,
            original_name=original_name,
            storage_name=storage_name,
            mime_type=mime_type,
            byte_size=byte_size,
            sha256=sha256,
            purpose=purpose,
            parse_status=parse_status,
            parse_error=parse_error,
            parsed_json=deepcopy(parsed_json),
        )
        self._session.add(record)
        self._session.flush()
        return self._to_project_file_record(record)

    def list_project_files(self, project_id: str) -> list[ProjectFileRecord] | None:
        if self._session.get(Project, project_id) is None:
            return None
        statement = select(ProjectFile).where(ProjectFile.project_id == project_id).order_by(ProjectFile.uploaded_at.desc())
        return [self._to_project_file_record(item) for item in self._session.scalars(statement)]

    def get_project_file(self, project_id: str, file_id: str) -> ProjectFileRecord | None:
        record = self._session.get(ProjectFile, file_id)
        if record is None or record.project_id != project_id:
            return None
        return self._to_project_file_record(record)

    def get_objects_by_refs(self, project_id: str, object_refs: Sequence[str]) -> list[FormalProjectObject]:
        """Return only confirmed objects explicitly selected by the current user."""
        refs = list(dict.fromkeys(object_refs))
        if not refs:
            return []
        statement = select(ProjectObject).where(
            ProjectObject.project_id == project_id,
            ProjectObject.object_id.in_(refs),
            ProjectObject.object_collection != "version_history",
        )
        records = list(self._session.scalars(statement))
        by_id = {record.object_id: record for record in records}
        missing = [ref for ref in refs if ref not in by_id]
        if missing:
            raise InvalidContextSelectionError(f"Unknown ProjectMemory references: {', '.join(missing)}")
        deprecated = [ref for ref in refs if by_id[ref].object_status == "deprecated"]
        if deprecated:
            raise InvalidContextSelectionError(f"引用对象已作废，无法作为上下文引用：{', '.join(deprecated)}")
        allowed_statuses = {"user_confirmed", "expert_confirmed", "validated", "partially_supported"}
        disallowed = [ref for ref in refs if by_id[ref].confirmation_status not in allowed_statuses or by_id[ref].object_status in {"proposed", "pending", "rejected"}]
        if disallowed:
            raise InvalidContextSelectionError("Only confirmed ProjectMemory objects may be selected.")
        return [self._to_formal_project_object(by_id[ref]) for ref in refs]

    @staticmethod
    def _execution_object_body(item: FormalProjectObject) -> dict[str, Any]:
        body = deepcopy(item.object_json)
        body.update({
            "object_id": item.object_id,
            "object_type": item.object_type,
            "object_status": item.object_status,
            "confirmation_status": item.confirmation_status,
            "object_version": item.object_version,
            "source_agent": item.source_agent,
        })
        return body

    @staticmethod
    def _object_evidence_ids(body: dict[str, Any]) -> list[str]:
        raw_values = body.get("evidence_ids", [])
        values = raw_values if isinstance(raw_values, list) else [body.get("evidence_id")]
        return [str(value) for value in values if isinstance(value, str) and value]

    @staticmethod
    def _selected_refs_from_objects(objects: Sequence[FormalProjectObject]) -> SelectedObjectRefs:
        mapping = {
            "research_questions": "research_question_ids", "candidate_innovations": "innovation_ids",
            "hypotheses": "hypothesis_ids", "experiment_plans": "experiment_plan_ids",
            "evaluation_metrics": "metric_ids", "results": "result_ids",
        }
        values: dict[str, list[str]] = {field: [] for field in mapping.values()}
        for item in objects:
            field = mapping.get(item.object_collection)
            if field:
                values[field].append(item.object_id)
        return SelectedObjectRefs(**values)

    def update_project_profile(
        self, project_id: str, profile_update: ProjectProfileUpdate
    ) -> ProjectProfileUpdateResult:
        """Apply a user-confirmed project-header update with strict optimistic version auditing."""
        if not isinstance(profile_update, ProjectProfileUpdate):
            raise TypeError("update_project_profile accepts only validated ProjectProfileUpdate objects.")
        project = self._require_project(project_id)
        if profile_update.base_project_version != project.project_version:
            raise ProjectVersionConflictError(
                "ProjectProfileUpdate base_project_version does not match the current project version."
            )

        attribute_mapping = {
            "research_topic": "research_topic",
            "research_background": "research_background",
            "research_objective": "research_objective",
            "research_constraints": "research_constraints_json",
        }
        changed_fields: list[str] = []
        for field_name in profile_update.provided_fields:
            attribute_name = attribute_mapping[field_name]
            new_value = getattr(profile_update, field_name)
            if getattr(project, attribute_name) != new_value:
                setattr(project, attribute_name, new_value)
                changed_fields.append(field_name)

        if not changed_fields:
            return ProjectProfileUpdateResult(
                project_context=self._to_context(project),
                applied=False,
                changed_fields=(),
                version_record=None,
            )

        updated_at = utc_now()
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        version_record = VersionRecord(
            version_record_id=generate_version_record_id(),
            project_version=next_project_version,
            previous_project_version=previous_project_version,
            change_type="update_project_profile",
            changed_object_ids=[],
            change_summary="更新项目资料：" + "、".join(PROJECT_FIELD_LABELS.get(field, field) for field in changed_fields),
            change_reason="用户通过 AG00 补充项目基本研究信息",
            changed_by="AG00_Zhiyan_Main",
            source_agent="AG00_Zhiyan_Main",
            confirmation_status="user_confirmed",
            created_at=updated_at,
        )
        project.project_version = next_project_version
        project.updated_at = updated_at
        self._session.add(
            ProjectObject(
                object_id=version_record.version_record_id,
                project_id=project_id,
                object_collection="version_history",
                object_type="VersionRecord",
                object_status="user_confirmed",
                confirmation_status="user_confirmed",
                content_nature=None,
                source_agent="AG00_Zhiyan_Main",
                source_agent_version=None,
                schema_version="1.0.0",
                object_version=1,
                object_json=version_record.model_dump(mode="json"),
                created_at=updated_at,
                updated_at=updated_at,
            )
        )
        self._session.flush()
        return ProjectProfileUpdateResult(
            project_context=self._to_context(project),
            applied=True,
            changed_fields=tuple(changed_fields),
            version_record=version_record,
        )

    def stage_memory_updates(
        self,
        project_id: str,
        memory_updates: Sequence[MemoryUpdate],
        request_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[PendingUpdateRecord]:
        """Atomically flush validated update proposals as internal pending records only."""
        project = self._session.get(Project, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project does not exist: {project_id}")

        updates = list(memory_updates)
        invalid_update = next((update for update in updates if not isinstance(update, MemoryUpdate)), None)
        if invalid_update is not None:
            raise TypeError("stage_memory_updates accepts only validated MemoryUpdate objects.")

        mismatched_update = next(
            (
                update
                for update in updates
                if update.base_project_version != project.project_version
            ),
            None,
        )
        if mismatched_update is not None:
            raise ProjectVersionConflictError(
                "MemoryUpdate base_project_version does not match the current project version."
            )

        update_ids = [update.update_id for update in updates]
        if len(update_ids) != len(set(update_ids)):
            raise DuplicatePendingUpdateError("The staging batch contains duplicate update IDs.")

        if update_ids:
            existing_update_id = self._session.scalar(
                select(PendingUpdate.update_id).where(PendingUpdate.update_id.in_(update_ids))
            )
            if existing_update_id is not None:
                raise DuplicatePendingUpdateError("A pending update with this update ID already exists.")

        pending_records = [
            PendingUpdate(
                update_id=update.update_id,
                project_id=project_id,
                base_project_version=update.base_project_version,
                request_id=request_id,
                trace_id=trace_id,
                source_agent=update.source_agent,
                memory_update_json=update.model_dump(mode="json"),
                processing_status="pending",
                processed_at=None,
                processed_by=None,
                processing_note=None,
                created_at=update.created_at,
            )
            for update in updates
        ]
        self._session.add_all(pending_records)
        self._session.flush()
        return [self._to_pending_update_record(record) for record in pending_records]

    def record_agent_trace(
        self,
        *,
        agent_request: AgentRequest,
        agent_id: str,
        call_status: str,
        agent_response: AgentResponse | None,
        errors: Sequence[ErrorItem],
        started_at: datetime,
        completed_at: datetime,
    ) -> AgentTraceRecord:
        """Persist a public-contract trace without vendor envelopes or runtime secrets."""
        if not isinstance(agent_request, AgentRequest):
            raise TypeError("record_agent_trace accepts only validated AgentRequest objects.")
        if agent_response is not None and not isinstance(agent_response, AgentResponse):
            raise TypeError("agent_response must be a validated AgentResponse object or None.")

        error_codes = [
            error.error_code.value if hasattr(error.error_code, "value") else str(error.error_code)
            for error in errors
        ]
        failure_summary = (
            json.dumps(
                {"call_status": call_status, "error_codes": error_codes},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if error_codes
            else None
        )
        trace = AgentTrace(
            trace_id=agent_request.trace_id,
            project_id=agent_request.project_id,
            request_id=agent_request.request_id,
            response_id=agent_response.response_id if agent_response is not None else None,
            agent_id=agent_response.agent_id if agent_response is not None else agent_id,
            agent_version=agent_response.agent_version if agent_response is not None else None,
            task_type=agent_request.task_type.value,
            call_status=call_status,
            request_json=agent_request.model_dump(mode="json"),
            response_json=(agent_response.model_dump(mode="json") if agent_response is not None else None),
            error_code=error_codes[0] if error_codes else None,
            error_message=failure_summary,
            started_at=started_at,
            completed_at=completed_at,
            created_at=completed_at,
        )
        self._session.add(trace)
        self._session.flush()
        return self._to_agent_trace_record(trace)

    def list_pending_updates(self, project_id: str) -> list[PendingUpdateRecord]:
        """List one project's pending records in deterministic creation/update-ID order."""
        statement = (
            select(PendingUpdate)
            .where(
                PendingUpdate.project_id == project_id,
                PendingUpdate.processing_status == "pending",
            )
            .order_by(PendingUpdate.created_at.asc(), PendingUpdate.update_id.asc())
        )
        return [self._to_pending_update_record(record) for record in self._session.scalars(statement)]

    def get_pending_update(self, project_id: str, update_id: str) -> PendingUpdateRecord | None:
        """Read one pending update only when it belongs to the requested project."""
        statement = select(PendingUpdate).where(
            PendingUpdate.project_id == project_id,
            PendingUpdate.update_id == update_id,
        )
        record = self._session.scalar(statement)
        return self._to_pending_update_record(record) if record is not None else None

    def get_session_project_id(self, session_id: str) -> str | None:
        """Read only the project currently bound to a session, without changing activity data."""
        session_state = self._session.get(SessionState, session_id)
        return session_state.project_id if session_state is not None else None

    def bind_session_to_project(self, session_id: str, project_id: str) -> None:
        """Create or update a minimal session binding while preserving its non-sensitive state JSON."""
        self._require_project(project_id)
        now = utc_now()
        session_state = self._session.get(SessionState, session_id)
        if session_state is None:
            session_state = SessionState(
                session_id=session_id,
                project_id=project_id,
                state_json={},
                created_at=now,
                updated_at=now,
                last_active_at=now,
            )
            self._session.add(session_state)
        else:
            session_state.project_id = project_id
            session_state.updated_at = now
            session_state.last_active_at = now
        self._session.flush()

    def get_objects(
        self,
        project_id: str,
        object_collection: str | None = None,
        object_status: str | None = None,
        confirmation_status: str | None = None,
        include_version_history: bool = False,
    ) -> list[FormalProjectObject] | None:
        """Read detached formal objects with exact filters and deterministic ordering only."""
        with self._session.no_autoflush:
            if self._session.get(Project, project_id) is None:
                return None

            statement = select(ProjectObject).where(ProjectObject.project_id == project_id)
            if not include_version_history:
                statement = statement.where(ProjectObject.object_collection != "version_history")
            if object_collection is not None:
                statement = statement.where(ProjectObject.object_collection == object_collection)
            if object_status is not None:
                statement = statement.where(ProjectObject.object_status == object_status)
            if confirmation_status is not None:
                statement = statement.where(ProjectObject.confirmation_status == confirmation_status)
            statement = statement.order_by(ProjectObject.created_at.asc(), ProjectObject.object_id.asc())
            return [self._to_formal_project_object(record) for record in self._session.scalars(statement)]

    def get_project_review(self, project_id: str) -> ProjectReview | None:
        """Read a factual project review without emitting writes or inferred narrative."""
        with self._session.no_autoflush:
            project = self._session.get(Project, project_id)
            if project is None:
                return None

            formal_object_filter = (
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection != "version_history",
            )
            formal_object_count = self._session.scalar(
                select(func.count()).select_from(ProjectObject).where(*formal_object_filter)
            )
            counts_by_collection = self._grouped_object_counts(project_id, ProjectObject.object_collection)
            counts_by_status = self._grouped_object_counts(project_id, ProjectObject.object_status)
            counts_by_confirmation = self._grouped_object_counts(project_id, ProjectObject.confirmation_status)
            pending_update_count = self._session.scalar(
                select(func.count()).select_from(PendingUpdate).where(
                    PendingUpdate.project_id == project_id,
                    PendingUpdate.processing_status == "pending",
                )
            )
            latest_record = self._session.scalar(
                select(ProjectObject)
                .where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_collection == "version_history",
                )
                .order_by(ProjectObject.created_at.desc(), ProjectObject.object_id.desc())
                .limit(1)
            )
            return ProjectReview(
                project_id=project.project_id,
                project_version=project.project_version,
                project_stage=project.project_stage,
                project_status=project.project_status,
                project_name=project.project_name,
                research_topic=project.research_topic,
                updated_at=project.updated_at,
                formal_object_count=int(formal_object_count or 0),
                object_counts_by_collection=counts_by_collection,
                object_counts_by_object_status=counts_by_status,
                object_counts_by_confirmation_status=counts_by_confirmation,
                pending_update_count=int(pending_update_count or 0),
                latest_version_record=(
                    VersionRecord.model_validate(latest_record.object_json) if latest_record is not None else None
                ),
            )

    def confirm_pending_update(
        self,
        project_id: str,
        update_id: str,
        confirmed_by: str,
        confirmation_note: str | None = None,
    ) -> PendingUpdateRecord:
        """Confirm one supported append proposal as an object and a VersionRecord without commit."""
        pending_update = self._require_pending_update(project_id, update_id)
        project = self._require_project(project_id)
        memory_update = MemoryUpdate.model_validate(pending_update.memory_update_json)

        # P023：确认建议是 append 语义（不覆盖已有对象），旧 base 版本不构成数据覆盖
        # 风险——放宽为"不得高于当前版本"，允许基于旧版本的建议在当前版本下确认。
        # 既有防护保留：目标对象未占用（DuplicateProjectObject）、目标对象未被改动
        # （TargetObjectMismatch）、建议仍为 pending（E203）。
        if memory_update.base_project_version > project.project_version:
            raise ProjectVersionConflictError(
                "MemoryUpdate base_project_version cannot exceed the current project version."
            )

        collection_spec = self._supported_append_collection(memory_update)
        id_field, object_type = collection_spec
        if memory_update.new_value.get(id_field) != memory_update.target_object_id:
            raise TargetObjectMismatchError(
                "MemoryUpdate target_object_id does not match the target object's ID field."
            )

        existing_record_id = self._session.scalar(
            select(ProjectObject.record_id).where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_id == memory_update.target_object_id,
            )
        )
        if existing_record_id is not None:
            raise DuplicateProjectObjectError(
                "A formal project object with this project ID and object ID already exists."
            )

        confirmed_at = utc_now()
        object_json = dict(memory_update.new_value)
        if "confirmation_status" in object_json:
            object_json["confirmation_status"] = "user_confirmed"
        if object_json.get("object_status") == "proposed":
            object_json["object_status"] = "user_confirmed"

        object_created_at = self._object_created_at(object_json, memory_update.created_at)
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        confirmed_object = ProjectObject(
            object_id=memory_update.target_object_id,
            project_id=project_id,
            object_collection=memory_update.target_collection,
            object_type=object_type,
            object_status=object_json.get("object_status", "user_confirmed"),
            confirmation_status="user_confirmed",
            content_nature=object_json.get("content_nature"),
            source_agent=memory_update.source_agent,
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=object_json,
            created_at=object_created_at,
            updated_at=confirmed_at,
        )
        version_record_id = generate_version_record_id()
        version_record_json = {
            "version_record_id": version_record_id,
            "project_version": next_project_version,
            "previous_project_version": previous_project_version,
            "change_type": f"append_{memory_update.target_collection}",
            "changed_object_ids": [memory_update.target_object_id],
            "change_summary": "经用户确认写入正式项目对象",
            "change_reason": "专业 Agent 输出，经用户确认写入",
            "changed_by": "AG00_Zhiyan_Main",
            "source_agent": memory_update.source_agent,
            "confirmation_status": "user_confirmed",
            "created_at": confirmed_at.isoformat(),
        }
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent=memory_update.source_agent,
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json=version_record_json,
            created_at=confirmed_at,
            updated_at=confirmed_at,
        )
        project.project_version = next_project_version
        project.updated_at = confirmed_at
        pending_update.processing_status = "confirmed"
        pending_update.processed_at = confirmed_at
        pending_update.processed_by = confirmed_by
        pending_update.processing_note = confirmation_note
        self._session.add_all([confirmed_object, version_record])
        self._session.flush()
        return self._to_pending_update_record(pending_update)

    def confirm_pending_updates(
        self,
        project_id: str,
        update_ids: Sequence[str],
        confirmed_by: str,
        confirmation_note: str | None = None,
    ) -> list[PendingUpdateRecord]:
        """Confirm one same-version batch atomically and increment the project once."""
        normalized_ids = list(dict.fromkeys(update_ids))
        if not normalized_ids:
            raise ValueError("At least one pending update is required.")
        if len(normalized_ids) != len(list(update_ids)):
            raise DuplicatePendingUpdateError("The confirmation batch contains duplicate update IDs.")

        project = self._require_project(project_id)
        pending_updates = [self._require_pending_update(project_id, update_id) for update_id in normalized_ids]
        memory_updates = [MemoryUpdate.model_validate(record.memory_update_json) for record in pending_updates]
        # P023：批量确认同样放宽为"不得高于当前版本"，允许同一批内混合旧 base 版本
        # 的建议（append 语义不构成覆盖风险）；重复对象/目标改动/E203 防护保留。
        stale_versions = [
            update.base_project_version
            for update in memory_updates
            if update.base_project_version > project.project_version
        ]
        if stale_versions:
            raise ProjectVersionConflictError(
                "MemoryUpdate base_project_version cannot exceed the current project version."
            )
        source_agents = {update.source_agent for update in memory_updates}
        if len(source_agents) != 1:
            raise ValueError("A confirmation batch must contain updates from one source Agent.")

        prepared: list[tuple[PendingUpdate, MemoryUpdate, str, str]] = []
        target_ids: set[str] = set()
        for pending_update, memory_update in zip(pending_updates, memory_updates, strict=True):
            id_field, object_type = self._supported_append_collection(memory_update)
            if memory_update.new_value.get(id_field) != memory_update.target_object_id:
                raise TargetObjectMismatchError(
                    "MemoryUpdate target_object_id does not match the target object's ID field."
                )
            if memory_update.target_object_id in target_ids:
                raise DuplicateProjectObjectError("A confirmation batch contains duplicate target object IDs.")
            target_ids.add(memory_update.target_object_id)
            existing_record_id = self._session.scalar(
                select(ProjectObject.record_id).where(
                    ProjectObject.project_id == project_id,
                    ProjectObject.object_id == memory_update.target_object_id,
                )
            )
            if existing_record_id is not None:
                raise DuplicateProjectObjectError(
                    "A formal project object with this project ID and object ID already exists."
                )
            prepared.append((pending_update, memory_update, id_field, object_type))

        confirmed_at = utc_now()
        previous_project_version = project.project_version
        next_project_version = previous_project_version + 1
        confirmed_objects: list[ProjectObject] = []
        for pending_update, memory_update, _id_field, object_type in prepared:
            object_json = dict(memory_update.new_value)
            if "confirmation_status" in object_json:
                object_json["confirmation_status"] = "user_confirmed"
            if object_json.get("object_status") == "proposed":
                object_json["object_status"] = "user_confirmed"
            confirmed_objects.append(
                ProjectObject(
                    object_id=memory_update.target_object_id,
                    project_id=project_id,
                    object_collection=memory_update.target_collection,
                    object_type=object_type,
                    object_status=object_json.get("object_status", "user_confirmed"),
                    confirmation_status="user_confirmed",
                    content_nature=object_json.get("content_nature"),
                    source_agent=memory_update.source_agent,
                    source_agent_version=None,
                    schema_version="1.0.0",
                    object_version=1,
                    object_json=object_json,
                    created_at=self._object_created_at(object_json, memory_update.created_at),
                    updated_at=confirmed_at,
                )
            )
            pending_update.processing_status = "confirmed"
            pending_update.processed_at = confirmed_at
            pending_update.processed_by = confirmed_by
            pending_update.processing_note = confirmation_note

        version_record_id = generate_version_record_id()
        version_record = ProjectObject(
            object_id=version_record_id,
            project_id=project_id,
            object_collection="version_history",
            object_type="VersionRecord",
            object_status="user_confirmed",
            confirmation_status="user_confirmed",
            content_nature=None,
            source_agent=next(iter(source_agents)),
            source_agent_version=None,
            schema_version="1.0.0",
            object_version=1,
            object_json={
                "version_record_id": version_record_id,
                "project_version": next_project_version,
                "previous_project_version": previous_project_version,
                "change_type": "append_batch",
                "changed_object_ids": [update.target_object_id for update in memory_updates],
                "change_summary": "经用户确认批量写入正式项目对象",
                "change_reason": "专业 Agent 输出，经用户确认写入",
                "changed_by": confirmed_by,
                "source_agent": next(iter(source_agents)),
                "confirmation_status": "user_confirmed",
                "created_at": confirmed_at.isoformat(),
            },
            created_at=confirmed_at,
            updated_at=confirmed_at,
        )
        project.project_version = next_project_version
        project.updated_at = confirmed_at
        self._session.add_all([*confirmed_objects, version_record])
        self._session.flush()
        return [self._to_pending_update_record(record) for record in pending_updates]

    def reject_pending_update(
        self,
        project_id: str,
        update_id: str,
        rejected_by: str,
        rejection_note: str | None = None,
    ) -> PendingUpdateRecord:
        """Reject one pending proposal without writing objects or changing project version."""
        pending_update = self._require_pending_update(project_id, update_id)
        rejected_at = utc_now()
        pending_update.processing_status = "rejected"
        pending_update.processed_at = rejected_at
        pending_update.processed_by = rejected_by
        pending_update.processing_note = rejection_note
        self._session.flush()
        return self._to_pending_update_record(pending_update)

    @staticmethod
    def _to_context(project: Project) -> ResearchProjectContext:
        return ResearchProjectContext(
            schema_version="1.0.0",
            project_id=project.project_id,
            project_version=project.project_version,
            project_name=project.project_name,
            owner_display_name=project.owner_display_name,
            research_domain=project.research_domain_json,
            project_stage=project.project_stage,
            project_status=project.project_status,
            created_at=project.created_at,
            updated_at=project.updated_at,
            research_topic=project.research_topic,
            research_background=project.research_background,
            research_objective=project.research_objective,
            research_constraints=project.research_constraints_json,
            input_files=[],
            sources=[],
            evidence=[],
            claims=[],
            research_questions=[],
            candidate_innovations=[],
            hypotheses=[],
            dataset_conditions={},
            experiment_plans=[],
            evaluation_metrics=[],
            results=[],
            conclusions=[],
            academic_materials=[],
            advisor_feedback=[],
            decision_records=[],
            evidence_graph=EvidenceGraph(),
            version_history=[],
            privacy=ProjectPrivacy.model_validate(project.privacy_json),
        )

    @staticmethod
    def _to_pending_update_record(record: PendingUpdate) -> PendingUpdateRecord:
        return PendingUpdateRecord(
            update_id=record.update_id,
            project_id=record.project_id,
            base_project_version=record.base_project_version,
            request_id=record.request_id,
            trace_id=record.trace_id,
            source_agent=record.source_agent,
            memory_update=MemoryUpdate.model_validate(record.memory_update_json),
            processing_status=record.processing_status,
            processed_at=record.processed_at,
            processed_by=record.processed_by,
            processing_note=record.processing_note,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_agent_trace_record(record: AgentTrace) -> AgentTraceRecord:
        return AgentTraceRecord(
            trace_id=record.trace_id,
            project_id=record.project_id,
            request_id=record.request_id,
            response_id=record.response_id,
            agent_id=record.agent_id,
            agent_version=record.agent_version,
            task_type=record.task_type,
            call_status=record.call_status,
            request_json=deepcopy(record.request_json),
            response_json=deepcopy(record.response_json),
            error_code=record.error_code,
            error_message=record.error_message,
            started_at=record.started_at,
            completed_at=record.completed_at,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_formal_project_object(record: ProjectObject) -> FormalProjectObject:
        return FormalProjectObject(
            object_id=record.object_id,
            object_collection=record.object_collection,
            object_type=record.object_type,
            object_status=record.object_status,
            confirmation_status=record.confirmation_status,
            object_version=record.object_version,
            content_nature=record.content_nature,
            source_agent=record.source_agent,
            source_agent_version=record.source_agent_version,
            schema_version=record.schema_version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            object_json=deepcopy(record.object_json),
        )

    @staticmethod
    def _to_project_file_record(record: ProjectFile) -> ProjectFileRecord:
        return ProjectFileRecord(
            file_id=record.file_id,
            project_id=record.project_id,
            original_name=record.original_name,
            storage_name=record.storage_name,
            mime_type=record.mime_type,
            byte_size=record.byte_size,
            sha256=record.sha256,
            purpose=record.purpose,
            parse_status=record.parse_status,
            parse_error=record.parse_error,
            parsed_json=deepcopy(record.parsed_json),
            uploaded_at=record.uploaded_at,
        )

    @staticmethod
    def _to_workspace_task(record: AgentTask) -> WorkspaceTask:
        return WorkspaceTask(
            task_id=record.task_id,
            project_id=record.project_id,
            agent_key=record.agent_key,
            task_prompt=record.task_prompt,
            context_refs=list(record.context_refs_json or []),
            source_task_id=record.source_task_id,
            status=record.status,
            result_summary=record.result_summary,
            result=deepcopy(record.result_json),
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _to_chat(record: Chat) -> ChatRecord:
        return ChatRecord(
            chat_id=record.chat_id,
            owner_user_id=record.owner_user_id,
            project_id=record.project_id,
            agent_key=record.agent_key,
            title=record.title,
            status=record.status,
            legacy_task_id=record.legacy_task_id,
            task_state=_bounded_task_state(record.task_state_json, record.agent_key),
            task_state_version=max(int(record.task_state_version or 1), 1),
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _to_chat_message(record: ChatMessage) -> ChatMessageRecord:
        return ChatMessageRecord(
            message_id=record.message_id,
            chat_id=record.chat_id,
            sequence_no=record.sequence_no,
            role=record.role,
            content=record.content,
            source_type=record.source_type,
            display_result=deepcopy(record.display_result_json),
            agent_run_id=record.agent_run_id,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_agent_run(record: AgentRun) -> AgentRunRecord:
        return AgentRunRecord(
            run_id=record.run_id,
            chat_id=record.chat_id,
            project_id=record.project_id,
            agent_key=record.agent_key,
            execution_target=record.execution_target,
            execution_mode=record.execution_mode,
            user_query=record.user_query,
            context_refs=list(record.context_refs_json or []),
            request_snapshot=deepcopy(record.request_snapshot_json),
            retry_of_run_id=record.retry_of_run_id,
            attempt_no=record.attempt_no,
            request_id=record.request_id,
            trace_id=record.trace_id,
            status=record.status,
            result_summary=record.result_summary,
            failure_category=record.failure_category,
            http_status=record.http_status,
            started_at=record.started_at,
            completed_at=record.completed_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    def _grouped_object_counts(self, project_id: str, column: Any) -> dict[str, int]:
        """Count formal (non-audit) objects by one exact persisted column without mutation."""
        statement = (
            select(column, func.count())
            .where(
                ProjectObject.project_id == project_id,
                ProjectObject.object_collection != "version_history",
            )
            .group_by(column)
        )
        return {str(value): int(count) for value, count in self._session.execute(statement)}

    def _require_project(self, project_id: str) -> Project:
        project = self._session.get(Project, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project does not exist: {project_id}")
        return project

    def _require_pending_update(self, project_id: str, update_id: str) -> PendingUpdate:
        pending_update = self._session.scalar(
            select(PendingUpdate).where(
                PendingUpdate.project_id == project_id,
                PendingUpdate.update_id == update_id,
            )
        )
        if pending_update is None:
            raise PendingUpdateNotFoundError("The pending update does not belong to this project.")
        if pending_update.processing_status != "pending":
            raise PendingUpdateDecisionStateError("Only pending updates can be confirmed or rejected.")
        return pending_update

    @staticmethod
    def _supported_append_collection(memory_update: MemoryUpdate) -> tuple[str, str]:
        supported_collections = {
            "sources": ("source_id", "Source"),
            "evidence": ("evidence_id", "EvidenceItem"),
            "claims": ("claim_id", "ClaimItem"),
            "research_questions": ("research_question_id", "ResearchQuestion"),
            "candidate_innovations": ("innovation_id", "CandidateInnovation"),
            "hypotheses": ("hypothesis_id", "ResearchHypothesis"),
            "experiment_plans": ("experiment_plan_id", "ExperimentPlan"),
            "evaluation_metrics": ("metric_id", "EvaluationMetric"),
            "results": ("result_id", "Result"),
            "conclusions": ("conclusion_id", "Conclusion"),
            "academic_materials": ("academic_material_id", "AcademicMaterial"),
        }
        if memory_update.operation.value != "append":
            raise UnsupportedMemoryUpdateError("Only MemoryUpdate.operation='append' is supported.")
        collection_spec = supported_collections.get(memory_update.target_collection)
        if collection_spec is None:
            raise UnsupportedMemoryUpdateError("This target collection is not supported for confirmation.")
        return collection_spec

    @staticmethod
    def _object_created_at(object_json: dict[str, Any], fallback: datetime) -> datetime:
        value = object_json.get("created_at")
        if value is None:
            return fallback
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        raise ValueError("Object created_at must be an ISO 8601 timestamp when present.")
