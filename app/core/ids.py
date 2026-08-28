"""Locally generated identifiers for new internal ProjectMemory records."""

from __future__ import annotations

from datetime import datetime, timezone
from secrets import token_hex


def generate_project_id() -> str:
    """Generate a high-entropy PRJ identifier without database or network access."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"PRJ-{timestamp}-{token_hex(3).upper()}"
