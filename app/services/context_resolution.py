"""AG00 project resolution and session binding before Router or specialist-Agent processing."""

from __future__ import annotations

from app.persistence.repositories import ProjectMemoryRepository
from app.schemas.common import ErrorItem
from app.schemas.entry import (
    Ag00UserInput,
    ResolvedProjectContext,
    ResolutionSource,
    ResolutionStatus,
)
from app.schemas.enums import ErrorCode


DEFAULT_NEW_PROJECT_NAME = "未命名项目"
DEFAULT_NEW_PROJECT_OWNER = "未指定用户"


def resolve_project_context(
    user_input: Ag00UserInput, repository: ProjectMemoryRepository, *, owner_user_id: int | None = None,
    owner_display_name: str | None = None,
) -> ResolvedProjectContext:
    """Resolve one project by explicit ID, session binding, or a new empty project in that order."""
    if user_input.project_id is not None:
        context = repository.get_project_context(user_input.project_id)
        if context is None:
            return _project_not_found(user_input.project_id)
        repository.bind_session_to_project(user_input.session_id, context.project_id)
        return _ready_result(ResolutionSource.EXPLICIT_PROJECT, context, repository)

    restored_project_id = repository.get_session_project_id(user_input.session_id)
    if restored_project_id is not None:
        context = repository.get_project_context(restored_project_id)
        if context is None:
            return _project_not_found(restored_project_id, ResolutionSource.SESSION_RESTORE)
        repository.bind_session_to_project(user_input.session_id, context.project_id)
        return _ready_result(ResolutionSource.SESSION_RESTORE, context, repository)

    context = repository.create_project(
        project_name=DEFAULT_NEW_PROJECT_NAME,
        owner_display_name=owner_display_name or DEFAULT_NEW_PROJECT_OWNER,
        owner_user_id=owner_user_id,
        research_topic=None,
        research_background=None,
        research_objective=None,
    )
    repository.bind_session_to_project(user_input.session_id, context.project_id)
    return _ready_result(ResolutionSource.NEW_PROJECT, context, repository)


def _ready_result(
    source: ResolutionSource,
    context,
    repository: ProjectMemoryRepository,
) -> ResolvedProjectContext:
    """Attach the matching snapshot without creating a routing or specialist-Agent payload."""
    snapshot = repository.get_context_snapshot(context.project_id)
    if snapshot is None:  # Defensive only: the context was just resolved from this repository.
        return _project_not_found(context.project_id, source)
    return ResolvedProjectContext(
        resolution_status=ResolutionStatus.READY,
        resolution_source=source,
        project_context=context,
        context_snapshot=snapshot,
        errors=[],
    )


def _project_not_found(
    project_id: str, source: ResolutionSource = ResolutionSource.EXPLICIT_PROJECT
) -> ResolvedProjectContext:
    """Return the public project-not-found error without changing project or session records."""
    return ResolvedProjectContext(
        resolution_status=ResolutionStatus.FAILED,
        resolution_source=source,
        project_context=None,
        context_snapshot=None,
        errors=[
            ErrorItem(
                error_code=ErrorCode.PROJECT_NOT_FOUND,
                message="The requested project does not exist.",
                field="project_id",
                recoverable=True,
                suggested_action="Verify the project ID before continuing.",
            )
        ],
    )
