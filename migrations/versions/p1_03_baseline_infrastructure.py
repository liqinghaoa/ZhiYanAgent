"""Baseline persistence infrastructure without business tables.

Revision ID: p1_03_baseline
Revises:
Create Date: 2026-08-28
"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "p1_03_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Leave business schema creation to future ProjectMemory migrations."""


def downgrade() -> None:
    """The baseline has no business schema to remove."""
