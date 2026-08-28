"""FastAPI dependencies for request-scoped ProjectMemory transactions."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session


def get_database_session(request: Request) -> Generator[Session, None, None]:
    """Yield the app-injected Session; routes decide whether to commit or roll back."""
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session
