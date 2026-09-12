"""Persist project-owned uploaded files and parse state."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "r3_03_project_files"
down_revision = "r3_02_specialist_task_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_files",
        sa.Column("file_id", sa.String(length=128), primary_key=True),
        sa.Column("project_id", sa.String(length=128), sa.ForeignKey("projects.project_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("original_name", sa.String(length=512), nullable=False),
        sa.Column("storage_name", sa.String(length=256), nullable=False, unique=True),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=128), nullable=False),
        sa.Column("parse_status", sa.String(length=32), nullable=False),
        sa.Column("parse_error", sa.Text(), nullable=True),
        sa.Column("parsed_json", sa.JSON(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("file_id LIKE 'FILE-%' AND length(file_id) > 5", name="ck_project_files_file_id_prefix"),
    )
    op.create_index("ix_project_files_project", "project_files", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_files_project", table_name="project_files")
    op.drop_table("project_files")
