"""Add persistent chats, messages, and execution runs without removing legacy tasks."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from alembic import op
import sqlalchemy as sa


revision = "r3_01_chats"
down_revision = "r2_05_agent_tasks"
branch_labels = None
depends_on = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_display_result(value: object) -> dict | None:
    """Keep only the browser allow-list while backfilling legacy transcripts."""
    if not isinstance(value, dict):
        return None
    scalar_keys = {
        "agent_title", "summary_text", "response_status", "call_state", "failure_category",
        "artifact_count", "evidence_count", "memory_update_count", "new_pending_count",
        "http_status", "elapsed_ms",
    }
    safe = {key: value[key] for key in scalar_keys if key in value and isinstance(value[key], (str, int, float, bool, type(None)))}
    for name, allowed in {
        "artifacts": {"artifact_type", "title", "summary", "content", "structured_data"},
        "evidence": {"title", "authors", "year", "venue_or_publisher", "doi", "url", "section", "evidence_summary", "evidence_level", "verification_status", "access_status"},
        "warnings": {"warning_code", "message"},
        "errors": {"error_code", "message", "field", "recoverable", "suggested_action"},
    }.items():
        entries = value.get(name)
        if not isinstance(entries, list):
            continue
        projected = []
        for entry in entries[:12]:
            if isinstance(entry, dict):
                projected.append({key: _sanitize_json(field) for key, field in entry.items() if key in allowed})
        safe[name] = projected
    return safe


def _sanitize_json(value: object, depth: int = 0) -> object:
    blocked = {"api_key", "api_secret", "authorization", "password", "token", "secret", "vendor_envelope", "request_json", "response_json"}
    if depth > 4:
        return None
    if isinstance(value, dict):
        return {str(key): _sanitize_json(field, depth + 1) for key, field in value.items() if str(key).lower() not in blocked}
    if isinstance(value, list):
        return [_sanitize_json(item, depth + 1) for item in value[:40]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)[:2000]


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("chat_id", sa.String(length=128), primary_key=True),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(length=128), sa.ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=True),
        sa.Column("agent_key", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("legacy_task_id", sa.String(length=128), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("chat_id LIKE 'CHT-%' AND length(chat_id) > 4", name="ck_chats_chat_id_prefix"),
        sa.CheckConstraint("agent_key IN ('ag01', 'ag02', 'ag03', 'ag04')", name="ck_chats_agent_key"),
        sa.CheckConstraint("status IN ('active', 'archived')", name="ck_chats_status"),
    )
    op.create_index("ix_chats_owner_updated", "chats", ["owner_user_id", "updated_at"])
    op.create_index("ix_chats_project_updated", "chats", ["project_id", "updated_at"])

    op.create_table(
        "agent_runs",
        sa.Column("run_id", sa.String(length=128), primary_key=True),
        sa.Column("chat_id", sa.String(length=128), sa.ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(length=128), sa.ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=True),
        sa.Column("agent_key", sa.String(length=16), nullable=False),
        sa.Column("execution_target", sa.String(length=16), nullable=False),
        sa.Column("execution_mode", sa.String(length=32), nullable=False),
        sa.Column("user_query", sa.Text(), nullable=False),
        sa.Column("context_refs_json", sa.JSON(), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("failure_category", sa.String(length=64), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("run_id LIKE 'RUN-%' AND length(run_id) > 4", name="ck_agent_runs_run_id_prefix"),
        sa.CheckConstraint("agent_key IN ('ag01', 'ag02', 'ag03', 'ag04')", name="ck_agent_runs_agent_key"),
        sa.CheckConstraint("execution_target IN ('specialist', 'spark')", name="ck_agent_runs_target"),
        sa.CheckConstraint("execution_mode IN ('direct', 'project_context', 'linked_pipeline')", name="ck_agent_runs_mode"),
        sa.CheckConstraint("status IN ('queued', 'running', 'success', 'partial_success', 'need_user_input', 'blocked', 'failed', 'cancelled')", name="ck_agent_runs_status"),
    )
    op.create_index("ix_agent_runs_chat_created", "agent_runs", ["chat_id", "created_at"])
    op.create_index("ix_agent_runs_project_created", "agent_runs", ["project_id", "created_at"])

    op.create_table(
        "chat_messages",
        sa.Column("message_id", sa.String(length=128), primary_key=True),
        sa.Column("chat_id", sa.String(length=128), sa.ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("display_result_json", sa.JSON(), nullable=True),
        sa.Column("agent_run_id", sa.String(length=128), sa.ForeignKey("agent_runs.run_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("message_id LIKE 'MSG-%' AND length(message_id) > 4", name="ck_chat_messages_id_prefix"),
        sa.CheckConstraint("sequence_no >= 1", name="ck_chat_messages_sequence_minimum"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        sa.CheckConstraint("source_type IN ('user', 'ag01', 'ag02', 'ag03', 'ag04', 'spark')", name="ck_chat_messages_source_type"),
        sa.UniqueConstraint("chat_id", "sequence_no", name="uq_chat_messages_chat_sequence"),
    )
    op.create_index("ix_chat_messages_chat_created", "chat_messages", ["chat_id", "created_at"])
    _backfill_legacy_tasks()


def _backfill_legacy_tasks() -> None:
    connection = op.get_bind()
    metadata = sa.MetaData()
    tasks = sa.Table("agent_tasks", metadata, autoload_with=connection)
    chats = sa.Table("chats", metadata, autoload_with=connection)
    messages = sa.Table("chat_messages", metadata, autoload_with=connection)
    runs = sa.Table("agent_runs", metadata, autoload_with=connection)
    for task in connection.execute(sa.select(tasks)).mappings():
        token = str(task["task_id"])[4:]
        chat_id = f"CHT-LEGACY-{token}"
        run_id = f"RUN-LEGACY-{token}"
        created_at = task.get("created_at") or _utc_now()
        updated_at = task.get("updated_at") or created_at
        result = task.get("result_json")
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except (TypeError, ValueError):
                result = None
        prompt = str(task.get("task_prompt") or "").strip()
        title = (prompt[:5] or str(task["agent_key"]).upper())
        connection.execute(chats.insert().values(
            chat_id=chat_id,
            owner_user_id=task["user_id"],
            project_id=task["project_id"],
            agent_key=task["agent_key"],
            title=title,
            status="active",
            legacy_task_id=task["task_id"],
            created_at=created_at,
            updated_at=updated_at,
        ))
        status = str(task.get("status") or "queued")
        if status == "draft":
            status = "queued"
        connection.execute(runs.insert().values(
            run_id=run_id,
            chat_id=chat_id,
            project_id=task["project_id"],
            agent_key=task["agent_key"],
            execution_target="specialist",
            execution_mode="project_context",
            user_query=prompt or "历史任务",
            context_refs_json=task.get("context_refs_json") or [],
            status=status,
            result_summary=task.get("result_summary"),
            created_at=created_at,
            updated_at=updated_at,
        ))
        legacy_messages = result.get("chat_messages", []) if isinstance(result, dict) else []
        for index, item in enumerate(legacy_messages if isinstance(legacy_messages, list) else [], start=1):
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                continue
            content = item.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            connection.execute(messages.insert().values(
                message_id=f"MSG-LEGACY-{token}-{index:04d}",
                chat_id=chat_id,
                sequence_no=index,
                role=item["role"],
                content=content,
                source_type="user" if item["role"] == "user" else task["agent_key"],
                display_result_json=_safe_display_result(item.get("display_result")),
                agent_run_id=run_id if item["role"] == "assistant" else None,
                created_at=created_at,
            ))


def downgrade() -> None:
    op.drop_index("ix_chat_messages_chat_created", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_agent_runs_project_created", table_name="agent_runs")
    op.drop_index("ix_agent_runs_chat_created", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index("ix_chats_project_updated", table_name="chats")
    op.drop_index("ix_chats_owner_updated", table_name="chats")
    op.drop_table("chats")
