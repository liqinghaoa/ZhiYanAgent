"""Persist local specialist-task readiness state on Chats."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "r3_02_specialist_task_state"
down_revision = "r3_01_chats"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chats", sa.Column("task_state_json", sa.JSON(), nullable=True))
    op.add_column(
        "chats",
        sa.Column("task_state_version", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("chats", "task_state_version")
    op.drop_column("chats", "task_state_json")
