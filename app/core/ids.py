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


def generate_chat_id() -> str:
    """Generate a high-entropy CHT identifier for a persistent conversation."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"CHT-{timestamp}-{token_hex(4).upper()}"


def generate_message_id() -> str:
    """Generate a high-entropy MSG identifier for a persistent chat message."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"MSG-{timestamp}-{token_hex(4).upper()}"


def generate_run_id() -> str:
    """Generate a high-entropy RUN identifier for one Agent or Spark execution."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"RUN-{timestamp}-{token_hex(4).upper()}"


def generate_file_id() -> str:
    """Generate a non-guessable FILE identifier for persisted project material."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"FILE-{timestamp}-{token_hex(4).upper()}"
