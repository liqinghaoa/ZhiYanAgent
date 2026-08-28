#!/usr/bin/env python3
"""P4-5: one controlled real AG01 call through AG00 trace and staging execution."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_hex
from typing import Any

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.adapters.xingchen.ag01_client import (  # noqa: E402
    AG01_AGENT_ID,
    XingchenAg01Client,
    XingchenAg01Config,
    XingchenCallState,
)
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.ids import generate_project_id  # noqa: E402
from app.persistence.database import create_database_engine, create_session_factory  # noqa: E402
from app.persistence.models import AgentTrace, PendingUpdate, Project, ProjectObject  # noqa: E402
from app.persistence.repositories import ProjectMemoryRepository  # noqa: E402
from app.schemas.ag01 import RequestPreparationStatus  # noqa: E402
from app.schemas.entry import Ag00UserInput  # noqa: E402
from app.schemas.enums import ProjectStage, TaskType  # noqa: E402
from app.schemas.project import ProjectContextSnapshot, ProjectPrivacy, ResearchProjectContext  # noqa: E402
from app.schemas.router import RoutingInput  # noqa: E402
from app.services.ag01_execution import execute_ag01_request  # noqa: E402
from app.services.request_preparation import prepare_ag01_request  # noqa: E402
from app.services.router import DeterministicRouter  # noqa: E402


EVENT = "p4_real_ag01_execution_trace"
WORKFLOW_OUTPUT_STATUSES = {"success", "partial_success"}

# Fixed non-sensitive input only. No real user material or uploaded files is used.
TEST_PROJECT_NAME = "P4-5受控执行复验项目"
TEST_OWNER = "P4-5验证"
TEST_DOMAIN = ["医学图像分析"]
TEST_SESSION_ID = "p4-5-real-execution-integration"
TEST_USER_QUERY = "请围绕小样本腹部 MRI 骨骼肌分割方法研究，识别可验证的研究问题与候选创新方向。"
TEST_RESEARCH_TOPIC = "小样本腹部 MRI 骨骼肌分割方法研究"
TEST_RESEARCH_BACKGROUND = "项目仅使用脱敏研究样例，需梳理研究空白与候选创新。"
TEST_RESEARCH_OBJECTIVE = "形成可验证的研究问题与候选创新方向"
TEST_RESEARCH_CONSTRAINTS = ["仅使用脱敏项目材料", "关键结论需要证据支持"]
TEST_REQUESTED_TASKS = [
    "literature_evidence",
    "method_comparison",
    "research_gap",
    "candidate_innovations",
]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _first_error_code(errors: list[Any] | tuple[Any, ...]) -> str | None:
    for error in errors:
        code = getattr(error, "error_code", None)
        if code is not None:
            return code.value if hasattr(code, "value") else str(code)
    return None


def _runtime_config(settings: Settings) -> XingchenAg01Config:
    return XingchenAg01Config(
        api_base=settings.xingchen_workflow_api_base,
        api_key=settings.xingchen_api_key,
        api_secret=settings.xingchen_api_secret,
        flow_id=settings.ag01_flow_id,
    )


def _dedicated_database_url() -> str:
    """Return a fresh Git-ignored SQLite location without touching the main Demo database."""
    data_dir = PROJECT_ROOT / "data"
    data_dir.mkdir(exist_ok=True)
    suffix = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{token_hex(3)}"
    database_path = data_dir / f"p4_05_real_execution_{suffix}.db"
    return f"sqlite:///{database_path.as_posix()}"


def _migrate_database(database_url: str) -> None:
    migration_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    migration_config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    # Alembic's normal progress log is not part of the allowed terminal summary.
    with contextlib.redirect_stderr(io.StringIO()):
        command.upgrade(migration_config, "head")


def _create_project_context(project_id: str) -> ResearchProjectContext:
    now = _utc_now()
    return ResearchProjectContext(
        schema_version="1.0.0",
        project_id=project_id,
        project_version=1,
        project_name=TEST_PROJECT_NAME,
        owner_display_name=TEST_OWNER,
        research_domain=TEST_DOMAIN,
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        project_status="active",
        created_at=now,
        updated_at=now,
        research_topic=TEST_RESEARCH_TOPIC,
        research_background=TEST_RESEARCH_BACKGROUND,
        research_objective=TEST_RESEARCH_OBJECTIVE,
        research_constraints=TEST_RESEARCH_CONSTRAINTS,
        input_files=[],
        privacy=ProjectPrivacy(
            contains_sensitive_data=False,
            deidentification_confirmed=True,
            blocked_fields=[],
        ),
    )


def _routing_input(project_id: str) -> RoutingInput:
    return RoutingInput(
        task_type=TaskType.RESEARCH_INSIGHT,
        project_id=project_id,
        project_stage=ProjectStage.RESEARCH_POSITIONING,
        research_topic=TEST_RESEARCH_TOPIC,
        research_background=TEST_RESEARCH_BACKGROUND,
        has_parseable_document=False,
        requested_tasks=TEST_REQUESTED_TASKS,
    )


def _user_input(project_id: str) -> Ag00UserInput:
    return Ag00UserInput(
        user_query=TEST_USER_QUERY,
        project_id=project_id,
        session_id=TEST_SESSION_ID,
        input_files=[],
        requested_language="zh-CN",
    )


def _trace_is_sanitized(trace: AgentTrace) -> bool:
    """Verify persisted values exclude known transport/authentication envelope fields."""
    stored = json.dumps(
        {
            "request_json": trace.request_json,
            "response_json": trace.response_json,
            "error_code": trace.error_code,
            "error_message": trace.error_message,
        },
        ensure_ascii=False,
    ).lower()
    forbidden = (
        "authorization",
        "xingchen_api_key",
        "xingchen_api_secret",
        "ag01_flow_id",
        "xingchen_workflow_api_base",
        "flow_id",
        "headers",
        "endpoint",
        "workflow_step",
        "error_outputs",
    )
    return not any(value in stored for value in forbidden)


def _failure_summary(*, call_state: str, failure_code: str | None, errors_count: int) -> dict[str, Any]:
    return {
        "event": EVENT,
        "mode": "real",
        "call_state": call_state,
        "contract_valid": False,
        "response_status": None,
        "failure_code": failure_code,
        "errors_count": errors_count,
        "trace_persisted": False,
        "trace_correlated": False,
        "trace_sanitized": False,
        "staging_branch_triggered": False,
        "staging_state": "not_applicable",
        "staged_update_count": 0,
        "pending_update_count": 0,
        "pending_updates_all_pending": False,
        "project_version": None,
        "formal_object_count": 0,
        "main_database_untouched": True,
    }


def run_real_integration(settings: Settings) -> int:
    """Run exactly one real adapter invocation through AG00 persistence orchestration."""
    missing_configuration = list(settings.ag01_missing_variable_names())
    if missing_configuration:
        summary = _failure_summary(call_state="blocked", failure_code=None, errors_count=0)
        summary["missing_configuration"] = missing_configuration
        _emit(summary)
        return 2

    database_url = _dedicated_database_url()
    try:
        _migrate_database(database_url)
    except Exception:
        _emit(_failure_summary(call_state="failed", failure_code="migration_failed", errors_count=0))
        return 4

    engine = create_database_engine(database_url)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            repository = ProjectMemoryRepository(session)
            project_context = _create_project_context(generate_project_id())
            repository.create_project(
                project_id=project_context.project_id,
                project_name=project_context.project_name,
                owner_display_name=project_context.owner_display_name,
                research_domain=project_context.research_domain,
                project_stage=project_context.project_stage,
                research_topic=project_context.research_topic,
                research_background=project_context.research_background,
                research_objective=project_context.research_objective,
                research_constraints=project_context.research_constraints,
                privacy=project_context.privacy.model_dump(mode="json"),
            )
            persisted_context = repository.get_project_context(project_context.project_id)
            snapshot = repository.get_context_snapshot(project_context.project_id)
            if persisted_context is None or snapshot is None:
                _emit(_failure_summary(call_state="failed", failure_code="project_context_unavailable", errors_count=0))
                return 4

            decision = DeterministicRouter().decide(_routing_input(project_context.project_id))
            preparation = prepare_ag01_request(
                _user_input(project_context.project_id), persisted_context, snapshot, decision
            )
            if preparation.status is not RequestPreparationStatus.READY or preparation.agent_request is None:
                summary = _failure_summary(
                    call_state="blocked",
                    failure_code=_first_error_code(preparation.errors),
                    errors_count=len(preparation.errors),
                )
                _emit(summary)
                return 2

            timeout = httpx.Timeout(
                connect=settings.xingchen_connect_timeout_seconds,
                read=settings.xingchen_read_timeout_seconds,
                write=settings.xingchen_read_timeout_seconds,
                pool=settings.xingchen_connect_timeout_seconds,
            )
            with httpx.Client(timeout=timeout) as http_client:
                client = XingchenAg01Client(config=_runtime_config(settings), http_client=http_client)
                execution = execute_ag01_request(
                    preparation.agent_request,
                    client=client,
                    repository=repository,
                    session=session,
                )
            session.commit()

        with session_factory() as verification_session:
            request = preparation.agent_request
            trace = verification_session.get(AgentTrace, request.trace_id)
            project = verification_session.get(Project, request.project_id)
            pending_updates = list(
                verification_session.scalars(
                    select(PendingUpdate).where(PendingUpdate.project_id == request.project_id)
                )
            )
            formal_object_count = int(
                verification_session.scalar(
                    select(func.count()).select_from(ProjectObject).where(
                        ProjectObject.project_id == request.project_id
                    )
                )
                or 0
            )

            response = execution.call_result.agent_response
            contract_valid = (
                execution.call_result.call_state is XingchenCallState.SUCCESS and response is not None
            )
            trace_correlated = bool(
                trace is not None
                and trace.trace_id == request.trace_id
                and trace.request_id == request.request_id
                and trace.project_id == request.project_id
                and trace.agent_id == AG01_AGENT_ID
                and trace.task_type == request.task_type.value
                and (
                    response is None
                    or trace.response_id == response.response_id
                )
            )
            memory_updates_count = len(response.memory_updates) if response is not None else 0
            pending_all_pending = all(item.processing_status == "pending" for item in pending_updates)
            staging_branch_triggered = memory_updates_count > 0
            staging_verified = (
                (not staging_branch_triggered and len(pending_updates) == 0)
                or (
                    staging_branch_triggered
                    and execution.staging_state.value == "staged"
                    and len(pending_updates) == memory_updates_count
                    and pending_all_pending
                )
            )
            passed = bool(
                contract_valid
                and trace is not None
                and trace_correlated
                and _trace_is_sanitized(trace)
                and project is not None
                and project.project_version == 1
                and formal_object_count == 0
                and staging_verified
                and response is not None
                and response.status.value in WORKFLOW_OUTPUT_STATUSES
            )
            summary = {
                "event": EVENT,
                "mode": "real",
                "call_state": execution.call_result.call_state.value,
                "contract_valid": contract_valid,
                "response_status": response.status.value if response is not None else None,
                "failure_code": _first_error_code(list(execution.errors)),
                "errors_count": len(response.errors) if response is not None else len(execution.errors),
                "warnings_count": len(response.warnings) if response is not None else 0,
                "artifacts_count": len(response.artifacts) if response is not None else 0,
                "memory_updates_count": memory_updates_count,
                "trace_persisted": trace is not None,
                "trace_correlated": trace_correlated,
                "trace_sanitized": trace is not None and _trace_is_sanitized(trace),
                "staging_branch_triggered": staging_branch_triggered,
                "staging_state": execution.staging_state.value,
                "staged_update_count": len(execution.staged_update_ids),
                "pending_update_count": len(pending_updates),
                "pending_updates_all_pending": pending_all_pending,
                "project_version": project.project_version if project is not None else None,
                "formal_object_count": formal_object_count,
                "main_database_untouched": True,
            }
            _emit(summary)
            return 0 if passed else 4
    except Exception:
        _emit(_failure_summary(call_state="failed", failure_code="execution_verification_failed", errors_count=0))
        return 4
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run exactly one real AG01 call through AG00 trace and staging execution."
    )
    parser.add_argument("--real", action="store_true", help="Allow one real AG01 call.")
    args = parser.parse_args(argv)
    if not args.real:
        _emit(
            {
                "event": EVENT,
                "mode": "offline",
                "call_state": "not_called",
                "message": "No network call was made; pass --real to allow exactly one.",
            }
        )
        return 0
    return run_real_integration(get_settings())


if __name__ == "__main__":
    sys.exit(main())
