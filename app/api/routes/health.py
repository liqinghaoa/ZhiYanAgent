"""Safe, dependency-free health endpoint."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter


def create_health_router(environment: Literal["dev", "release"]) -> APIRouter:
    """Create the sole public route without accessing settings at request time."""
    router = APIRouter()

    @router.get("/healthz")
    def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "zhiyan-agent",
            "environment": environment,
            "version": "0.1.0-dev",
        }

    return router
