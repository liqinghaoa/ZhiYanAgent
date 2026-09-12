"""Persist page-level Agent tasks for the composable workspace."""

from alembic import op
import sqlalchemy as sa


revision = "r2_05_agent_tasks"
down_revision = "r2_01_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_tasks",
        sa.Column("task_id", sa.String(length=128), primary_key=True),
        sa.Column("project_id", sa.String(length=128), sa.ForeignKey("projects.project_id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(length=16), nullable=False),
        sa.Column("task_prompt", sa.Text(), nullable=False),
        sa.Column("context_refs_json", sa.JSON(), nullable=False),
        sa.Column("source_task_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("task_id LIKE 'TSK-%' AND length(task_id) > 4", name="ck_agent_tasks_task_id_prefix"),
        sa.CheckConstraint("status IN ('draft', 'queued', 'running', 'success', 'partial_success', 'need_user_input', 'blocked', 'failed', 'cancelled')", name="ck_agent_tasks_status"),
    )
    op.create_index("ix_agent_tasks_project_created", "agent_tasks", ["project_id", "created_at"])
    op.create_index("ix_agent_tasks_user_id", "agent_tasks", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_tasks_user_id", table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_project_created", table_name="agent_tasks")
    op.drop_table("agent_tasks")
