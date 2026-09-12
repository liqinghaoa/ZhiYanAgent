"""Allow initially unknown project research fields to be SQL NULL.

Revision ID: p2_01_1_nullable_initial_fields
Revises: p2_01_projectmemory
Create Date: 2026-08-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "p2_01_1_nullable_initial_fields"
down_revision: Union[str, Sequence[str], None] = "p2_01_projectmemory"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Use SQLite batch mode to remove the three NOT NULL constraints safely."""
    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column("research_topic", existing_type=sa.Text(), nullable=True)
        batch_op.alter_column("research_background", existing_type=sa.Text(), nullable=True)
        batch_op.alter_column("research_objective", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    """Refuse a lossy downgrade when existing projects contain SQL NULL values."""
    connection = op.get_bind()
    null_count = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM projects "
            "WHERE research_topic IS NULL "
            "OR research_background IS NULL "
            "OR research_objective IS NULL"
        )
    ).scalar_one()
    if null_count:
        raise RuntimeError(
            "Cannot restore NOT NULL initial project fields while projects contain SQL NULL values."
        )

    with op.batch_alter_table("projects") as batch_op:
        batch_op.alter_column("research_topic", existing_type=sa.Text(), nullable=False)
        batch_op.alter_column("research_background", existing_type=sa.Text(), nullable=False)
        batch_op.alter_column("research_objective", existing_type=sa.Text(), nullable=False)
