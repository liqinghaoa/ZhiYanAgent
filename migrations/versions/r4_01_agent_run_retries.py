"""Persist replay-safe request snapshots and retry lineage for Agent runs."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "r4_01_agent_run_retries"
down_revision = "r3_03_project_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.add_column(sa.Column("request_snapshot_json", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("retry_of_run_id", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"))
        batch.create_foreign_key("fk_agent_runs_retry_of", "agent_runs", ["retry_of_run_id"], ["run_id"], ondelete="SET NULL")
        batch.create_check_constraint("ck_agent_runs_attempt_positive", "attempt_no >= 1")


def downgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.drop_constraint("ck_agent_runs_attempt_positive", type_="check")
        batch.drop_constraint("fk_agent_runs_retry_of", type_="foreignkey")
        batch.drop_column("attempt_no")
        batch.drop_column("retry_of_run_id")
        batch.drop_column("request_snapshot_json")
