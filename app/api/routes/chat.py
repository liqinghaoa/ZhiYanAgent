from __future__ import annotations

import json
from typing import Any

import httpx

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_dependencies import require_current_user
from app.api.dependencies import get_database_session
from app.persistence.models import AgentTask, Project, User
from app.persistence.repositories import InvalidContextSelectionError, ProjectMemoryRepository, ProjectNotFoundError
from app.services.context_assembler import ContextAssembler
from app.services.demo_agents import build_direct_agent_request, get_demo_agent_spec
from app.services.ag01_execution import execute_ag01_request
from app.services.spark_chat import SparkChatClient, SparkChatConfig, SparkChatError


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    agent_key: str = Field(default="ag01", pattern=r"^ag0[1-4]$")
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    chat_id: str | None = Field(default=None, min_length=1, max_length=128)
    context_refs: list[str] = Field(default_factory=list, max_length=100)
    attachments: list[dict[str, str]] = Field(default_factory=list, max_length=10)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value

    @field_validator("context_refs")
    @classmethod
    def normalize_context_refs(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("context_refs must contain unique non-blank values")
        return normalized

    @model_validator(mode="after")
    def validate_project_context(self) -> "ChatRequest":
        if self.task_id is not None and self.project_id is None:
            raise ValueError("task_id requires project_id")
        if self.context_refs and self.project_id is None and self.chat_id is None:
            raise ValueError("context_refs require project_id")
        return self


class ChatCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_key: str = Field(pattern=r"^ag0[1-4]$")
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    title: str = Field(default="新对话", min_length=1, max_length=64)


class ChatRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    context_refs: list[str] = Field(default_factory=list, max_length=100)
    attachments: list[dict[str, str]] = Field(default_factory=list, max_length=10)
    execution_target: str | None = Field(default=None, pattern=r"^(specialist|spark)$")

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message must not be blank")
        return normalized

    @field_validator("context_refs")
    @classmethod
    def normalize_context_refs(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("context_refs must contain unique non-blank values")
        return normalized


def create_chat_router() -> APIRouter:
    router = APIRouter(prefix="/api/chat", tags=["chat"], dependencies=[Depends(require_current_user)])

    @router.post("/chats", response_model=None)
    def create_chat(body: ChatCreateRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if user_id is None:
            return JSONResponse(status_code=401, content={"error": "authentication_required"})
        repository = ProjectMemoryRepository(session)
        try:
            chat = repository.create_chat(user_id, body.agent_key, project_id=body.project_id, title=body.title)
            session.commit()
        except ProjectNotFoundError:
            session.rollback()
            return JSONResponse(status_code=404, content={"error": "project_not_found"})
        return {"chat": _chat_payload(chat)}

    @router.get("/chats", response_model=None)
    def list_chats(request: Request, session: Session = Depends(get_database_session)) -> dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        return {"chats": [] if user_id is None else [_chat_payload(item) for item in ProjectMemoryRepository(session).list_chats(user_id)]}

    @router.get("/chats/{chat_id}", response_model=None)
    def get_chat(chat_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        chat = ProjectMemoryRepository(session).get_chat(chat_id, user_id or -1)
        return {"chat": _chat_payload(chat)} if chat is not None else JSONResponse(status_code=404, content={"error": "chat_not_found"})

    @router.patch("/chats/{chat_id}", response_model=None)
    def rename_chat(chat_id: str, body: dict[str, str], request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        try:
            chat = ProjectMemoryRepository(session).update_chat_title(chat_id, user_id or -1, str(body.get("title") or ""))
            if chat is None:
                return JSONResponse(status_code=404, content={"error": "chat_not_found"})
            session.commit()
            return {"chat": _chat_payload(chat)}
        except ValueError:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "invalid_chat_title"})

    @router.delete("/chats/{chat_id}", response_model=None)
    def delete_chat(chat_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        deleted = ProjectMemoryRepository(session).delete_chat(chat_id, user_id or -1)
        if not deleted:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        session.commit()
        return {"deleted": True, "chat_id": chat_id}

    @router.get("/chats/{chat_id}/messages", response_model=None)
    def list_chat_messages(chat_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        messages = ProjectMemoryRepository(session).list_chat_messages(chat_id, user_id or -1)
        if messages is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        return {"chat_id": chat_id, "messages": [_message_payload(item) for item in messages]}

    @router.post("/chats/{chat_id}/run", response_model=None)
    def run_chat(chat_id: str, body: ChatRunRequest, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if user_id is None:
            return JSONResponse(status_code=401, content={"error": "authentication_required"})
        repository = ProjectMemoryRepository(session)
        chat = repository.get_chat(chat_id, user_id)
        if chat is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        repository.append_chat_message(chat_id, user_id, role="user", content=body.message, source_type="user")
        selected_context: dict[str, Any] = {}
        if chat.project_id:
            try:
                snapshot = repository.get_context_snapshot(chat.project_id, body.context_refs)
            except InvalidContextSelectionError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_context_selection"})
            if snapshot is not None:
                selected_context = snapshot.model_dump(mode="json")
        target = body.execution_target or _classify_execution_target(body.message, chat.agent_key)
        run = repository.create_agent_run(chat_id, user_id, execution_target=target, execution_mode="project_context" if chat.project_id else "direct", user_query=body.message, context_refs=body.context_refs)
        if run is None:
            session.rollback()
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        if target == "spark":
            result = _run_spark_for_chat(body, chat, request, session, repository, user_id)
            spark_ok = bool(result.get("content"))
            repository.complete_agent_run(run.run_id, user_id, status="success" if spark_ok else "failed", result_summary=result.get("content"), failure_category=result.get("failure_category"), http_status=result.get("http_status"))
            if spark_ok:
                repository.append_chat_message(chat_id, user_id, role="assistant", content=result["content"], source_type="spark", agent_run_id=run.run_id)
            session.commit()
            return {**result, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "spark"}
        spec = get_demo_agent_spec(chat.agent_key)
        if spec is None:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "unsupported_agent"})
        try:
            agent_request = build_direct_agent_request(spec, user_query=body.message, session_id=f"chat-{chat_id}", project_context=(repository.get_project_context(chat.project_id) if chat.project_id else None), selected_context=selected_context, attachments=body.attachments)
            client, close_client = request.app.state.demo_agent_client_lease_factory(spec)
            try:
                if chat.project_id:
                    execution = execute_ag01_request(agent_request, client=client, repository=repository, session=session, agent_id=spec.agent_id)
                    response = execution.call_result.agent_response
                    errors = [*execution.errors, *(response.errors if response is not None else [])]
                    status = response.status.value if response is not None else execution.call_result.call_state.value
                    payload = _specialist_result_payload(spec, execution.call_result, response, errors, execution.staged_update_ids)
                else:
                    call_result = client.invoke(agent_request)
                    response = call_result.agent_response
                    if response is not None:
                        response = response.model_copy(update={"memory_updates": []})
                    errors = [*call_result.errors, *(response.errors if response is not None else [])]
                    status = response.status.value if response is not None else call_result.call_state.value
                    payload = _specialist_result_payload(spec, call_result, response, errors, ())
                    payload["trace_persisted"] = False
            finally:
                if close_client is not None:
                    close_client()
            repository.complete_agent_run(run.run_id, user_id, status=status, result_summary=payload.get("summary_text"), request_id=agent_request.request_id, trace_id=agent_request.trace_id, failure_category=payload.get("failure_category"), http_status=payload.get("http_status"))
            repository.append_chat_message(chat_id, user_id, role="assistant", content=payload.get("summary_text") or "专业 Agent 已返回结构化结果。", source_type=chat.agent_key, display_result=payload, agent_run_id=run.run_id)
            session.commit()
            return {**payload, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "specialist"}
        except Exception:
            session.rollback()
            return JSONResponse(status_code=502, content={"error": "specialist_execution_failed"})

    @router.post("/complete", response_model=None)
    def complete(
        body: ChatRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        settings = request.app.state.settings
        system = (
            "你是智研工坊的通用科研辅助助手。回答普通概念、方法和研究问题，"
            "不要伪造文献或实验结果；当用户需要专业 Agent 工作流时，建议其明确提出任务。"
            "项目上下文只用于解释和衔接，不得把待确认内容说成正式项目知识。"
        )
        context_messages_or_error = _build_context_messages(body, request, session)
        if isinstance(context_messages_or_error, JSONResponse):
            return context_messages_or_error
        attachment_text = "\n\n".join(
            f"【附件：{item.get('name', '未命名')}】\n{item.get('content', '')[:120000]}"
            for item in body.attachments if item.get("content")
        )
        user_content = body.message + ("\n\n请结合以下附件内容回答：\n" + attachment_text if attachment_text else "")
        try:
            result = SparkChatClient(
                SparkChatConfig(
                    api_base=settings.spark_api_base,
                    api_password=settings.spark_router_api_password,
                    model=settings.spark_router_model or "4.0Ultra",
                    temperature=settings.spark_router_temperature or 0.2,
                    timeout_seconds=settings.spark_router_timeout_seconds,
                )
            ).complete(
                [
                    {"role": "system", "content": system},
                    *context_messages_or_error,
                    {"role": "user", "content": user_content},
                ]
            )
        except Exception:
            return JSONResponse(status_code=502, content={"error": "chat_request_failed"})
        return {"content": result["content"], "model": result["model"], "agent_key": body.agent_key}

    return router


def _chat_payload(chat: Any) -> dict[str, Any]:
    return {
        "chat_id": chat.chat_id,
        "owner_user_id": chat.owner_user_id,
        "project_id": chat.project_id,
        "agent_key": chat.agent_key,
        "title": chat.title,
        "status": chat.status,
        "created_at": chat.created_at.isoformat(),
        "updated_at": chat.updated_at.isoformat(),
    }


def _message_payload(message: Any) -> dict[str, Any]:
    return {
        "message_id": message.message_id,
        "chat_id": message.chat_id,
        "sequence_no": message.sequence_no,
        "role": message.role,
        "content": message.content,
        "source_type": message.source_type,
        "display_result": message.display_result,
        "agent_run_id": message.agent_run_id,
        "created_at": message.created_at.isoformat(),
    }


def _classify_execution_target(message: str, agent_key: str) -> str:
    import re
    if re.search(r"什么意思|什么是|解释|如何理解|为何|为什么|含义|区别", message, re.I):
        return "spark"
    return "specialist"


def _run_spark_for_chat(body: ChatRunRequest, chat: Any, request: Request, session: Session, repository: ProjectMemoryRepository, user_id: int) -> dict[str, Any]:
    settings = request.app.state.settings
    context_messages = ContextAssembler(repository).for_chat(chat.chat_id, user_id, current_question=body.message, context_refs=body.context_refs, project_id=chat.project_id)
    attachment_text = "\n\n".join(f"【附件：{item.get('name', '未命名')}】\n{item.get('content', '')[:30000]}" for item in body.attachments if item.get("content"))
    user_content = body.message + (("\n\n请结合以下附件内容回答：\n" + attachment_text) if attachment_text else "")
    system = "你是智研工坊的通用科研辅助助手。基于对话上下文回答概念和解释问题，不伪造文献、实验结果或项目知识。"
    try:
        result = SparkChatClient(SparkChatConfig(api_base=settings.spark_api_base, api_password=settings.spark_router_api_password, model=settings.spark_router_model or "4.0Ultra", temperature=settings.spark_router_temperature or 0.2, timeout_seconds=settings.spark_router_timeout_seconds)).complete([{"role": "system", "content": system}, *context_messages, {"role": "user", "content": user_content}])
        return {"content": result["content"], "model": result["model"], "agent_key": chat.agent_key}
    except SparkChatError as error:
        return {"content": None, "model": settings.spark_router_model or "4.0Ultra", "agent_key": chat.agent_key, "failure_category": error.category, "http_status": error.http_status, "error": "spark_request_failed"}
    except httpx.TimeoutException:
        return {"content": None, "model": settings.spark_router_model or "4.0Ultra", "agent_key": chat.agent_key, "failure_category": "timeout", "error": "spark_request_failed"}
    except httpx.RequestError:
        return {"content": None, "model": settings.spark_router_model or "4.0Ultra", "agent_key": chat.agent_key, "failure_category": "transport_error", "error": "spark_request_failed"}
    except RuntimeError as error:
        category = "configuration_missing" if str(error) == "spark_configuration_missing" else "response_missing"
        return {"content": None, "model": settings.spark_router_model or "4.0Ultra", "agent_key": chat.agent_key, "failure_category": category, "error": "spark_request_failed"}
    except Exception:
        return {"content": None, "model": settings.spark_router_model or "4.0Ultra", "agent_key": chat.agent_key, "failure_category": "transport_error", "error": "spark_request_failed"}


def _specialist_result_payload(spec: Any, call_result: Any, response: Any, errors: list[Any], staged_ids: Any) -> dict[str, Any]:
    error_payload = [{"error_code": getattr(item.error_code, "value", str(item.error_code)), "message": item.message, "field": item.field, "recoverable": item.recoverable, "suggested_action": item.suggested_action} for item in errors]
    return {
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
        "errors": error_payload,
        "artifact_count": len(response.artifacts) if response is not None else 0,
        "evidence_count": len(response.evidence) if response is not None else 0,
        "memory_update_count": len(response.memory_updates) if response is not None else 0,
        "new_pending_count": len(tuple(staged_ids)),
        "trace_persisted": bool(staged_ids) or call_result.call_state.value in {"success", "failed"},
    }


def _build_context_messages(
    body: ChatRequest,
    request: Request,
    session: Session,
) -> list[dict[str, str]] | JSONResponse:
    """Load only owned task history and explicitly selected confirmed memory."""
    user: User | None = getattr(request.state, "current_user", None)
    auth_required = bool(getattr(request.app.state, "auth_required", False))
    repository = ProjectMemoryRepository(session)
    if body.chat_id is not None:
        owner_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        chat = repository.get_chat(body.chat_id, owner_id or -1)
        if chat is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        assembler = ContextAssembler(repository)
        return assembler.for_chat(
            body.chat_id,
            owner_id or -1,
            current_question=body.message,
            context_refs=body.context_refs,
            project_id=chat.project_id,
        )
    if body.project_id is None:
        return []

    project = session.get(Project, body.project_id)
    if project is None or (
        auth_required and (user is None or project.owner_user_id != user.id)
    ):
        return JSONResponse(status_code=404, content={"error": "project_not_found"})

    task: AgentTask | None = None
    if body.task_id is not None:
        statement = select(AgentTask).where(
            AgentTask.task_id == body.task_id,
            AgentTask.project_id == body.project_id,
        )
        if auth_required and user is not None:
            statement = statement.where(AgentTask.user_id == user.id)
        task = session.scalar(statement)
        if task is None:
            return JSONResponse(status_code=404, content={"error": "task_not_found"})

    object_refs = [ref for ref in body.context_refs if not ref.startswith("project-")]
    try:
        selected_objects = repository.get_objects_by_refs(body.project_id, object_refs)
    except InvalidContextSelectionError:
        return JSONResponse(status_code=422, content={"error": "invalid_context_selection"})

    context_payload: dict[str, Any] = {
        "project_id": body.project_id,
        "project_version": project.project_version,
        "selected_confirmed_objects": [
            {
                "object_id": item.object_id,
                "collection": item.object_collection,
                "object_type": item.object_type,
                "confirmation_status": item.confirmation_status,
                "content": _compact_safe_value(item.object_json),
            }
            for item in selected_objects
        ],
    }
    if "project-profile" in body.context_refs:
        context_payload["research_topic"] = project.research_topic
        context_payload["research_objective"] = project.research_objective
        context_payload["research_constraints"] = project.research_constraints_json
    if "project-background" in body.context_refs:
        context_payload["research_background"] = project.research_background

    messages: list[dict[str, str]] = []
    if any(value for key, value in context_payload.items() if key not in {"project_id", "project_version"}):
        messages.append(
            {
                "role": "system",
                "content": "以下是用户明确选择的已确认项目上下文：\n"
                + json.dumps(context_payload, ensure_ascii=False, separators=(",", ":"))[:24000],
            }
        )

    if task is not None:
        history = repository.list_workspace_chat_messages(
            task.task_id,
            body.project_id,
            task.user_id,
        ) or []
        # The browser persists the current user message before invoking Spark.
        if history and history[-1]["role"] == "user":
            last_user_content = history[-1]["content"].strip()
            if last_user_content == body.message or last_user_content.startswith(body.message + "\n\n附件："):
                history = history[:-1]
        messages.extend(_compact_history(history))
    return messages


def _compact_history(history: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep recent visible dialogue under a conservative 32K-model budget."""
    remaining = 24000
    selected: list[dict[str, str]] = []
    for item in reversed(history[-12:]):
        content = item["content"].strip()
        if not content:
            continue
        content = content[-min(len(content), 8000, remaining):]
        if not content:
            break
        selected.append({"role": item["role"], "content": content})
        remaining -= len(content)
        if remaining <= 0:
            break
    return list(reversed(selected))


_SENSITIVE_KEY_PARTS = ("secret", "password", "authorization", "api_key", "apikey", "token")


def _compact_safe_value(value: Any, *, depth: int = 0) -> Any:
    """Bound confirmed object context and drop credential-shaped fields defensively."""
    if depth >= 5:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            str(key): _compact_safe_value(item, depth=depth + 1)
            for key, item in list(value.items())[:80]
            if not any(part in str(key).lower() for part in _SENSITIVE_KEY_PARTS)
        }
    if isinstance(value, list):
        return [_compact_safe_value(item, depth=depth + 1) for item in value[:50]]
    if isinstance(value, str):
        return value[:4000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:1000]
