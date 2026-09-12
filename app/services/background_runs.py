"""Short-transaction background execution for persisted specialist runs."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable

from app.services.ag01_execution import execute_ag01_request
from app.services.demo_agents import get_demo_agent_spec
from app.adapters.xingchen.ag01_client import XingchenAg01CallResult, XingchenCallState, XingchenFailureCategory
from app.schemas.common import ErrorItem
from app.schemas.enums import ErrorCode


logger = logging.getLogger(__name__)


class _TimedClient:
    def __init__(self, client: Any, timeout_seconds: int) -> None:
        self._client, self._timeout_seconds = client, timeout_seconds

    def invoke(self, agent_request: Any) -> XingchenAg01CallResult:
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zhiyan-provider-timeout")
        future = executor.submit(self._client.invoke, agent_request)
        try:
            return future.result(timeout=self._timeout_seconds)
        except FutureTimeout:
            future.cancel()
            return XingchenAg01CallResult(
                call_state=XingchenCallState.FAILED, agent_response=None, response_json=None,
                failure_category=XingchenFailureCategory.TIMEOUT,
                errors=[ErrorItem(error_code=ErrorCode.WORKFLOW_TIMEOUT, message="专业 Agent 执行超时。", field=None, recoverable=True, suggested_action="可稍后重试该运行。")],
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)


def execute_specialist_run(
    *,
    session_factory: Callable[[], Any],
    client_lease_factory: Callable[[Any], tuple[Any, Any]],
    run_id: str,
    chat_id: str,
    owner_user_id: int,
    agent_key: str,
    agent_request: Any,
    project_backed: bool,
    timeout_seconds: int,
) -> None:
    """Call the provider outside a database transaction, then write its result."""
    spec = get_demo_agent_spec(agent_key)
    if spec is None:
        return
    from app.persistence.repositories import ProjectMemoryRepository

    with session_factory() as session:
        repository = ProjectMemoryRepository(session)
        run = repository.get_agent_run(run_id, owner_user_id)
        if run is None or run.status == "cancelled":
            return
        repository.start_agent_run(run_id, owner_user_id)
        # End the ownership/read transaction before crossing the slow provider boundary.
        session.commit()
        client, close_client = client_lease_factory(spec)
        timed_client = _TimedClient(client, timeout_seconds)
        try:
            # No database session has pending work while this potentially slow call runs.
            if project_backed:
                execution = execute_ag01_request(
                    agent_request, client=timed_client, repository=repository, session=session, agent_id=spec.agent_id
                )
                response = execution.call_result.agent_response
                errors = [*execution.errors, *(response.errors if response is not None else [])]
                call_result = execution.call_result
                staged_ids = execution.staged_update_ids
            else:
                call_result = timed_client.invoke(agent_request)
                response = call_result.agent_response
                if response is not None:
                    response = response.model_copy(update={"memory_updates": []})
                errors = [*call_result.errors, *(response.errors if response is not None else [])]
                staged_ids = ()
            current = repository.get_agent_run(run_id, owner_user_id)
            if current is None or current.status == "cancelled":
                session.rollback()
                return
            status = response.status.value if response is not None else call_result.call_state.value
            payload = {
                "agent_key": spec.key,
                "agent_title": spec.title,
                "call_state": call_result.call_state.value,
                "failure_category": call_result.failure_category.value if call_result.failure_category else None,
                "http_status": call_result.http_status,
                "response_status": response.status.value if response is not None else None,
                "summary_text": response.summary_text if response is not None else None,
                "artifacts": [item.model_dump(mode="json") for item in response.artifacts] if response is not None else [],
                "evidence": [item.model_dump(mode="json") for item in response.evidence] if response is not None else [],
                "warnings": [item.model_dump(mode="json") for item in response.warnings] if response is not None else [],
                "errors": [{"error_code": str(item.error_code), "message": item.message, "field": item.field, "recoverable": item.recoverable, "suggested_action": item.suggested_action} for item in errors],
                "new_pending_count": len(tuple(staged_ids)),
                "trace_persisted": project_backed,
            }
            repository.complete_agent_run(run_id, owner_user_id, status=status, result_summary=payload["summary_text"], request_id=agent_request.request_id, trace_id=agent_request.trace_id, failure_category=payload["failure_category"], http_status=payload["http_status"])
            repository.append_chat_message(chat_id, owner_user_id, role="assistant", content=payload["summary_text"] or "专业 Agent 已返回结构化结果。", source_type=agent_key, display_result=payload, agent_run_id=run_id)
            session.commit()
        except Exception:
            logger.exception("background specialist run failed")
            session.rollback()
            try:
                repository.complete_agent_run(run_id, owner_user_id, status="failed", result_summary="专业 Agent 本次执行未完成，请检查输入后重试。", failure_category="execution_error")
                session.commit()
            except Exception:
                session.rollback()
        finally:
            if close_client is not None:
                close_client()
