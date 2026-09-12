"""ProjectMemory relational records without repository or business behavior."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.base import Base


def utc_now() -> datetime:
    """Return an aware UTC timestamp for auditable persistence records."""
    return datetime.now(timezone.utc)


class Project(Base):
    """Core project header; detailed research objects live in project_objects."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("project_version >= 1", name="ck_projects_project_version_minimum"),
        CheckConstraint(
            "project_id LIKE 'PRJ-%' AND length(project_id) > 4",
            name="ck_projects_project_id_prefix",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    project_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    project_name: Mapped[str] = mapped_column(String(512), nullable=False)
    owner_display_name: Mapped[str] = mapped_column(String(512), nullable=False)
    research_domain_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    project_stage: Mapped[str] = mapped_column(String(128), nullable=False)
    project_status: Mapped[str] = mapped_column(String(128), nullable=False)
    research_topic: Mapped[str | None] = mapped_column(Text, nullable=True)
    research_background: Mapped[str | None] = mapped_column(Text, nullable=True)
    research_objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    research_constraints_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    privacy_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class ProjectObject(Base):
    """One formal, non-deleted research object from the public contract."""

    __tablename__ = "project_objects"
    __table_args__ = (
        UniqueConstraint("project_id", "object_id", name="uq_project_objects_project_object"),
        CheckConstraint("object_version >= 1", name="ck_project_objects_object_version_minimum"),
        Index("ix_project_objects_project_collection", "project_id", "object_collection"),
        Index("ix_project_objects_project_status", "project_id", "object_status"),
        Index("ix_project_objects_project_confirmation", "project_id", "confirmation_status"),
    )

    record_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_id: Mapped[str] = mapped_column(String(128), nullable=False)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=False
    )
    object_collection: Mapped[str] = mapped_column(String(128), nullable=False)
    object_type: Mapped[str] = mapped_column(String(128), nullable=False)
    object_status: Mapped[str] = mapped_column(String(128), nullable=False)
    confirmation_status: Mapped[str] = mapped_column(String(128), nullable=False)
    content_nature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_agent: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_agent_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    object_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    object_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class ProjectFile(Base):
    """One project-owned source file and its server-side parse projection."""

    __tablename__ = "project_files"
    __table_args__ = (
        CheckConstraint("file_id LIKE 'FILE-%' AND length(file_id) > 5", name="ck_project_files_file_id_prefix"),
        Index("ix_project_files_project", "project_id"),
    )

    file_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=False)
    original_name: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_name: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    parsed_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class PendingUpdate(Base):
    """An un-applied MemoryUpdate proposal and its internal processing audit."""

    __tablename__ = "pending_updates"
    __table_args__ = (
        CheckConstraint(
            "update_id LIKE 'UPD-%' AND length(update_id) > 4",
            name="ck_pending_updates_update_id_prefix",
        ),
        CheckConstraint("base_project_version >= 1", name="ck_pending_updates_base_version_minimum"),
        CheckConstraint(
            "request_id IS NULL OR request_id LIKE 'REQ-%'",
            name="ck_pending_updates_request_id_prefix",
        ),
        CheckConstraint(
            "trace_id IS NULL OR trace_id LIKE 'TRC-%'",
            name="ck_pending_updates_trace_id_prefix",
        ),
        CheckConstraint(
            "processing_status IN ('pending', 'confirmed', 'rejected')",
            name="ck_pending_updates_processing_status",
        ),
    )

    update_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=False
    )
    base_project_version: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_agent: Mapped[str] = mapped_column(String(128), nullable=False)
    memory_update_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    processing_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    processing_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AgentTrace(Base):
    """A sanitized trace record; it intentionally has no transport-authentication fields."""

    __tablename__ = "agent_traces"
    __table_args__ = (
        CheckConstraint(
            "trace_id LIKE 'TRC-%' AND length(trace_id) > 4",
            name="ck_agent_traces_trace_id_prefix",
        ),
        CheckConstraint(
            "request_id IS NULL OR request_id LIKE 'REQ-%'",
            name="ck_agent_traces_request_id_prefix",
        ),
        CheckConstraint(
            "response_id IS NULL OR response_id LIKE 'RSP-%'",
            name="ck_agent_traces_response_id_prefix",
        ),
        Index("ix_agent_traces_project_id", "project_id"),
        Index("ix_agent_traces_request_id", "request_id"),
        Index("ix_agent_traces_agent_id", "agent_id"),
        Index("ix_agent_traces_created_at", "created_at"),
    )

    trace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    response_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    task_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    call_status: Mapped[str] = mapped_column(String(128), nullable=False)
    request_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    response_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class SessionState(Base):
    """Minimal AG00 session association; it does not replace ProjectMemory."""

    __tablename__ = "session_state"

    session_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=True
    )
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentTask(Base):
    """Persistent page-level task record for one user-selected Agent run."""

    __tablename__ = "agent_tasks"
    __table_args__ = (
        CheckConstraint("task_id LIKE 'TSK-%' AND length(task_id) > 4", name="ck_agent_tasks_task_id_prefix"),
        CheckConstraint("status IN ('draft', 'queued', 'running', 'success', 'partial_success', 'need_user_input', 'blocked', 'failed', 'cancelled')", name="ck_agent_tasks_status"),
        Index("ix_agent_tasks_project_created", "project_id", "created_at"),
        Index("ix_agent_tasks_user_id", "user_id"),
    )

    task_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    agent_key: Mapped[str] = mapped_column(String(16), nullable=False)
    task_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    context_refs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    source_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class Chat(Base):
    """One persistent Agent conversation, optionally associated with a project."""

    __tablename__ = "chats"
    __table_args__ = (
        CheckConstraint("chat_id LIKE 'CHT-%' AND length(chat_id) > 4", name="ck_chats_chat_id_prefix"),
        CheckConstraint("agent_key IN ('ag01', 'ag02', 'ag03', 'ag04')", name="ck_chats_agent_key"),
        CheckConstraint("status IN ('active', 'archived')", name="ck_chats_status"),
        Index("ix_chats_owner_updated", "owner_user_id", "updated_at"),
        Index("ix_chats_project_updated", "project_id", "updated_at"),
    )

    chat_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=True
    )
    agent_key: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    legacy_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    task_state_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    task_state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AgentRun(Base):
    """One auditable execution within a Chat, without vendor payloads or credentials."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint("run_id LIKE 'RUN-%' AND length(run_id) > 4", name="ck_agent_runs_run_id_prefix"),
        CheckConstraint("agent_key IN ('ag01', 'ag02', 'ag03', 'ag04')", name="ck_agent_runs_agent_key"),
        CheckConstraint("execution_target IN ('specialist', 'spark')", name="ck_agent_runs_target"),
        CheckConstraint(
            "execution_mode IN ('direct', 'project_context', 'linked_pipeline')",
            name="ck_agent_runs_mode",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'success', 'partial_success', 'need_user_input', 'blocked', 'failed', 'cancelled')",
            name="ck_agent_runs_status",
        ),
        Index("ix_agent_runs_chat_created", "chat_id", "created_at"),
        Index("ix_agent_runs_project_created", "project_id", "created_at"),
    )

    run_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=True
    )
    agent_key: Mapped[str] = mapped_column(String(16), nullable=False)
    execution_target: Mapped[str] = mapped_column(String(16), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    user_query: Mapped[str] = mapped_column(Text, nullable=False)
    context_refs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    request_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    retry_of_run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.run_id", ondelete="SET NULL"), nullable=True)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class ChatMessage(Base):
    """One safe, user-visible transcript item in a persistent Chat."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("message_id LIKE 'MSG-%' AND length(message_id) > 4", name="ck_chat_messages_id_prefix"),
        CheckConstraint("sequence_no >= 1", name="ck_chat_messages_sequence_minimum"),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        CheckConstraint(
            "source_type IN ('user', 'ag01', 'ag02', 'ag03', 'ag04', 'spark')",
            name="ck_chat_messages_source_type",
        ),
        UniqueConstraint("chat_id", "sequence_no", name="uq_chat_messages_chat_sequence"),
        Index("ix_chat_messages_chat_created", "chat_id", "created_at"),
    )

    message_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    agent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.run_id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
