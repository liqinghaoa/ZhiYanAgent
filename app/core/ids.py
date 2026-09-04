"""Locally generated identifiers for new internal ProjectMemory records."""

from __future__ import annotations

from datetime import datetime, timezone
from secrets import token_hex


def generate_project_id() -> str:
    """Generate a high-entropy PRJ identifier without database or network access."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"PRJ-{timestamp}-{token_hex(3).upper()}"


def generate_version_record_id() -> str:
    """Generate a high-entropy VER identifier for an auditable project version record."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"VER-{timestamp}-{token_hex(3).upper()}"


def generate_request_id() -> str:
    """Generate a high-entropy REQ identifier without persistence or network access."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"REQ-{timestamp}-{token_hex(3).upper()}"


def generate_trace_id() -> str:
    """Generate a high-entropy TRC identifier without persistence or network access."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"TRC-{timestamp}-{token_hex(3).upper()}"


def generate_task_id() -> str:
    """Generate a high-entropy TSK identifier for a persisted workspace task."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"TSK-{timestamp}-{token_hex(3).upper()}"
