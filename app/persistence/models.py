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
