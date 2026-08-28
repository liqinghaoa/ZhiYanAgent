"""Create ProjectMemory relational storage tables.

Revision ID: p2_01_projectmemory
Revises: p1_03_baseline
Create Date: 2026-08-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "p2_01_projectmemory"
down_revision: Union[str, Sequence[str], None] = "p1_03_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create only ProjectMemory storage structure and audit constraints."""
    op.create_table(
        "projects",
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("project_version", sa.Integer(), nullable=False),
        sa.Column("project_name", sa.String(length=512), nullable=False),
        sa.Column("owner_display_name", sa.String(length=512), nullable=False),
        sa.Column("research_domain_json", sa.JSON(), nullable=False),
        sa.Column("project_stage", sa.String(length=128), nullable=False),
        sa.Column("project_status", sa.String(length=128), nullable=False),
        sa.Column("research_topic", sa.Text(), nullable=False),
        sa.Column("research_background", sa.Text(), nullable=False),
        sa.Column("research_objective", sa.Text(), nullable=False),
        sa.Column("research_constraints_json", sa.JSON(), nullable=False),
        sa.Column("privacy_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("project_version >= 1", name="ck_projects_project_version_minimum"),
        sa.CheckConstraint(
            "project_id LIKE 'PRJ-%' AND length(project_id) > 4",
            name="ck_projects_project_id_prefix",
        ),
        sa.PrimaryKeyConstraint("project_id"),
    )
    op.create_table(
        "project_objects",
        sa.Column("record_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("object_id", sa.String(length=128), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("object_collection", sa.String(length=128), nullable=False),
        sa.Column("object_type", sa.String(length=128), nullable=False),
        sa.Column("object_status", sa.String(length=128), nullable=False),
        sa.Column("confirmation_status", sa.String(length=128), nullable=False),
        sa.Column("content_nature", sa.String(length=128), nullable=True),
        sa.Column("source_agent", sa.String(length=128), nullable=True),
        sa.Column("source_agent_version", sa.String(length=128), nullable=True),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("object_version", sa.Integer(), nullable=False),
        sa.Column("object_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("object_version >= 1", name="ck_project_objects_object_version_minimum"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("record_id"),
        sa.UniqueConstraint("project_id", "object_id", name="uq_project_objects_project_object"),
    )
    op.create_index("ix_project_objects_project_collection", "project_objects", ["project_id", "object_collection"])
    op.create_index("ix_project_objects_project_status", "project_objects", ["project_id", "object_status"])
    op.create_index(
        "ix_project_objects_project_confirmation",
        "project_objects",
        ["project_id", "confirmation_status"],
    )
    op.create_table(
        "pending_updates",
        sa.Column("update_id", sa.String(length=128), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("base_project_version", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("trace_id", sa.String(length=128), nullable=True),
        sa.Column("source_agent", sa.String(length=128), nullable=False),
        sa.Column("memory_update_json", sa.JSON(), nullable=False),
        sa.Column("processing_status", sa.String(length=16), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_by", sa.String(length=128), nullable=True),
        sa.Column("processing_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "update_id LIKE 'UPD-%' AND length(update_id) > 4",
            name="ck_pending_updates_update_id_prefix",
        ),
        sa.CheckConstraint("base_project_version >= 1", name="ck_pending_updates_base_version_minimum"),
        sa.CheckConstraint(
            "request_id IS NULL OR request_id LIKE 'REQ-%'",
            name="ck_pending_updates_request_id_prefix",
        ),
        sa.CheckConstraint(
            "trace_id IS NULL OR trace_id LIKE 'TRC-%'",
            name="ck_pending_updates_trace_id_prefix",
        ),
        sa.CheckConstraint(
            "processing_status IN ('pending', 'confirmed', 'rejected')",
            name="ck_pending_updates_processing_status",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("update_id"),
    )
    op.create_table(
        "agent_traces",
        sa.Column("trace_id", sa.String(length=128), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("response_id", sa.String(length=128), nullable=True),
        sa.Column("agent_id", sa.String(length=128), nullable=False),
        sa.Column("agent_version", sa.String(length=128), nullable=True),
        sa.Column("task_type", sa.String(length=128), nullable=True),
        sa.Column("call_status", sa.String(length=128), nullable=False),
        sa.Column("request_json", sa.JSON(), nullable=True),
        sa.Column("response_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "trace_id LIKE 'TRC-%' AND length(trace_id) > 4",
            name="ck_agent_traces_trace_id_prefix",
        ),
        sa.CheckConstraint(
            "request_id IS NULL OR request_id LIKE 'REQ-%'",
            name="ck_agent_traces_request_id_prefix",
        ),
        sa.CheckConstraint(
            "response_id IS NULL OR response_id LIKE 'RSP-%'",
            name="ck_agent_traces_response_id_prefix",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("trace_id"),
    )
    op.create_index("ix_agent_traces_project_id", "agent_traces", ["project_id"])
    op.create_index("ix_agent_traces_request_id", "agent_traces", ["request_id"])
    op.create_index("ix_agent_traces_agent_id", "agent_traces", ["agent_id"])
    op.create_index("ix_agent_traces_created_at", "agent_traces", ["created_at"])
    op.create_table(
        "session_state",
        sa.Column("session_id", sa.String(length=256), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=True),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.project_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("session_id"),
    )


def downgrade() -> None:
    """Remove the five P2-1 tables in reverse foreign-key dependency order."""
    op.drop_table("session_state")
    op.drop_index("ix_agent_traces_created_at", table_name="agent_traces")
    op.drop_index("ix_agent_traces_agent_id", table_name="agent_traces")
    op.drop_index("ix_agent_traces_request_id", table_name="agent_traces")
    op.drop_index("ix_agent_traces_project_id", table_name="agent_traces")
    op.drop_table("agent_traces")
    op.drop_table("pending_updates")
    op.drop_index("ix_project_objects_project_confirmation", table_name="project_objects")
    op.drop_index("ix_project_objects_project_status", table_name="project_objects")
    op.drop_index("ix_project_objects_project_collection", table_name="project_objects")
    op.drop_table("project_objects")
    op.drop_table("projects")
