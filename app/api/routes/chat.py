from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_dependencies import require_current_user
from app.api.dependencies import get_database_session
from app.persistence.models import AgentTask, Project, User
from app.persistence.repositories import InvalidContextSelectionError, ProjectMemoryRepository
from app.services.spark_chat import SparkChatClient, SparkChatConfig


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    agent_key: str = Field(default="ag01", pattern=r"^ag0[1-4]$")
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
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
        if self.context_refs and self.project_id is None:
            raise ValueError("context_refs require project_id")
        return self


def create_chat_router() -> APIRouter:
    router = APIRouter(prefix="/api/chat", tags=["chat"], dependencies=[Depends(require_current_user)])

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


def _build_context_messages(
    body: ChatRequest,
    request: Request,
    session: Session,
) -> list[dict[str, str]] | JSONResponse:
    """Load only owned task history and explicitly selected confirmed memory."""
    if body.project_id is None:
        return []

    user: User | None = getattr(request.state, "current_user", None)
    auth_required = bool(getattr(request.app.state, "auth_required", False))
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

    repository = ProjectMemoryRepository(session)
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
