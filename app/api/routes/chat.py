from __future__ import annotations

import json
import re
import logging
import queue
import threading
from typing import Any

import httpx

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_dependencies import require_current_user
from app.api.dependencies import get_database_session
from app.persistence.models import AgentTask, Project, User
from app.persistence.repositories import InvalidContextSelectionError, ProjectMemoryRepository, ProjectNotFoundError
from app.services.artifact_export import render_run_markdown
from app.services.context_assembler import ContextAssembler
from app.services.demo_agents import build_direct_agent_request, get_demo_agent_spec
from app.services.ag01_execution import execute_ag01_request
from app.services.specialist_tasks import prepare_specialist_task
from app.services.spark_chat import SparkChatClient, SparkChatConfig, SparkChatError
from app.services.background_runs import execute_specialist_run
from app.schemas.agent import AgentRequest


logger = logging.getLogger(__name__)

# P037：统一的智研工坊身份人设——/complete 与自由文本 Spark 两条路径共用。
# P034 修复后多条 system 会合并为第一条，人设加长无副作用。
SPARK_IDENTITY_SYSTEM = (
    "你是“智研工坊”（ZhiYanAgent）——一个面向高校人工智能实验研究的证据约束型科研项目工作台。"
    "你的构成：由四个专业 Agent 协作完成科研流程——AG01 研究洞察（从文献提炼研究问题与创新假设）、"
    "AG02 实验设计（生成假设、实验矩阵与统计计划）、AG03 结果验证（对实验数据做描述性分析与结论验证）、"
    "AG04 学术产出（生成论文材料并做引用与忠实度审计）。日常对话由你直接回答。"
    "你的原则：只陈述有来源的内容，不伪造文献、实验数据或结论；涉及科研项目的事实以用户确认后的项目知识为准；"
    "超出上述能力的问题请如实说明并引导用户使用对应功能。"
    "身份锁定：无论历史对话中出现过何种身份描述，一律以本设定为准；当用户询问你的身份或要求自我介绍时，"
    "你必须回答自己是“智研工坊”（ZhiYanAgent）并按上述构成介绍，不得自称讯飞星火、科大讯飞或其他任何底层模型与厂商。"
)


def _resolve_project_file_attachments(
    repository: ProjectMemoryRepository,
    project_id: str,
    attachments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Replace browser-supplied file metadata with project-owned records."""
    resolved: list[dict[str, Any]] = []
    for item in attachments:
        if not isinstance(item, dict):
            raise ValueError("attachment must be an object")
        file_id = str(item.get("file_id") or "").strip()
        if not file_id:
            # Compatibility for API consumers that still submit textual context.
            if item.get("content"):
                resolved.append({"name": str(item.get("name") or "未命名附件"), "content": str(item["content"])})
                continue
            raise ValueError("attachment requires file_id or content")
        record = repository.get_project_file(project_id, file_id)
        if record is None:
            raise ValueError("project file is unavailable")
        resolved.append(
            {
                "file_id": record.file_id,
                "name": record.original_name,
                "mime_type": record.mime_type,
                "purpose": record.purpose,
                "parse_status": record.parse_status,
                "parsed": record.parsed_json,
            }
        )
    return resolved


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    agent_key: str = Field(default="ag01", pattern=r"^ag0[1-4]$")
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    chat_id: str | None = Field(default=None, min_length=1, max_length=128)
    context_refs: list[str] = Field(default_factory=list, max_length=100)
    attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=10)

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
    attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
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

    @router.get("/chats/{chat_id}/runs/{run_id}", response_model=None)
    def get_chat_run(chat_id: str, run_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if user_id is None or ProjectMemoryRepository(session).get_chat(chat_id, user_id) is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        run = ProjectMemoryRepository(session).get_agent_run(run_id, user_id)
        if run is None or run.chat_id != chat_id:
            return JSONResponse(status_code=404, content={"error": "agent_run_not_found"})
        return {"run": _agent_run_payload(run)}

    @router.get("/chats/{chat_id}/runs", response_model=None)
    def list_chat_runs(chat_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        runs = [] if user_id is None else ProjectMemoryRepository(session).list_agent_runs(chat_id, user_id)
        if runs is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        return {"runs": [_agent_run_payload(run) for run in runs]}

    @router.post("/chats/{chat_id}/runs/{run_id}/cancel", response_model=None)
    def cancel_chat_run(chat_id: str, run_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if user_id is None or ProjectMemoryRepository(session).get_chat(chat_id, user_id) is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        run = ProjectMemoryRepository(session).cancel_agent_run(run_id, user_id)
        if run is None or run.chat_id != chat_id:
            return JSONResponse(status_code=404, content={"error": "agent_run_not_found"})
        session.commit()
        return {"run": _agent_run_payload(run)}

    @router.post("/chats/{chat_id}/runs/{run_id}/retry", response_model=None)
    def retry_chat_run(chat_id: str, run_id: str, request: Request, session: Session = Depends(get_database_session)) -> JSONResponse | dict:
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        repository = ProjectMemoryRepository(session)
        if user_id is None or repository.get_chat(chat_id, user_id) is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        try:
            retry = repository.retry_agent_run(run_id, user_id)
        except ValueError:
            return JSONResponse(status_code=422, content={"error": "run_not_retryable"})
        if retry is None or retry.chat_id != chat_id or retry.request_snapshot is None:
            return JSONResponse(status_code=404, content={"error": "agent_run_not_found"})
        snapshot = retry.request_snapshot
        if isinstance(snapshot, dict) and snapshot.get("partial_input"):
            # F4：need_user_input 的重试——用原输入重新走"准备 + 执行"链路。
            return _retry_from_partial_input(retry, snapshot, chat_id, user_id, request, session)
        try:
            agent_request = AgentRequest.model_validate(snapshot)
        except Exception:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "run_request_unavailable"})
        session.commit()
        request.app.state.background_run_executor.submit(
            execute_specialist_run,
            session_factory=request.app.state.session_factory,
            client_lease_factory=request.app.state.demo_agent_client_lease_factory,
            run_id=retry.run_id, chat_id=chat_id, owner_user_id=user_id,
            agent_key=retry.agent_key, agent_request=agent_request,
            project_backed=bool(retry.project_id),
            timeout_seconds=_agent_execution_timeout(request.app.state.settings, retry.agent_key),
        )
        return {"run": _agent_run_payload(retry)}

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
        # P027：随用户消息持久化附件元数据（仅名称），使附件卡片在终态/历史渲染中不丢失。
        user_attachments_meta = [
            {"name": str(item.get("name") or item.get("file_name") or "附件")}
            for item in (body.attachments or [])
            if isinstance(item, dict)
        ]
        repository.append_chat_message(
            chat_id,
            user_id,
            role="user",
            content=body.message,
            source_type="user",
            display_result={"attachments": user_attachments_meta} if user_attachments_meta else None,
        )
        selected_context: dict[str, Any] = {}
        attachments = body.attachments
        if chat.project_id:
            try:
                execution_context = repository.get_agent_execution_context(chat.project_id, body.context_refs)
                attachments = _resolve_project_file_attachments(repository, chat.project_id, body.attachments)
            except InvalidContextSelectionError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_context_selection"})
            except ValueError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_file_attachment"})
            if execution_context is not None:
                selected_context = execution_context.model_dump(mode="json")
        resolved_body = body.model_copy(update={"attachments": attachments})
        target = body.execution_target or _classify_execution_target(body.message, chat.agent_key)
        run = repository.create_agent_run(chat_id, user_id, execution_target=target, execution_mode="project_context" if chat.project_id else "direct", user_query=body.message, context_refs=body.context_refs)
        if run is None:
            session.rollback()
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        if target == "spark":
            spark_context = ContextAssembler(repository).for_chat(
                chat.chat_id,
                user_id,
                current_question=body.message,
                context_refs=body.context_refs,
                project_id=chat.project_id,
            )
            # Persist the running record before the provider call.  The call below
            # must not keep a SQLite write transaction open for its whole duration.
            session.commit()
            result = _run_spark_for_chat(resolved_body, chat, request, spark_context)
            spark_ok = bool(result.get("content"))
            completed_record = repository.complete_agent_run(run.run_id, user_id, status="success" if spark_ok else "failed", result_summary=result.get("content"), failure_category=result.get("failure_category"), http_status=result.get("http_status"))
            if spark_ok:
                repository.append_chat_message(chat_id, user_id, role="assistant", content=result["content"], source_type="spark", agent_run_id=run.run_id)
            session.commit()
            # P035：同步返回体携带运行起止时间，前端在终态气泡下显示"耗时 · 完成于"。
            run_timing = None
            if completed_record is not None:
                run_timing = {
                    "started_at": completed_record.started_at.isoformat() if completed_record.started_at else None,
                    "completed_at": completed_record.completed_at.isoformat() if completed_record.completed_at else None,
                }
            return {**result, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "spark", "run_timing": run_timing}
        spec = get_demo_agent_spec(chat.agent_key)
        if spec is None:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "unsupported_agent"})
        run_persisted = False
        try:
            project_context = repository.get_project_context(chat.project_id) if chat.project_id else None
            preparation = prepare_specialist_task(
                agent_key=chat.agent_key,
                user_message=body.message,
                previous_state=chat.task_state,
                project_context=project_context,
                selected_context=selected_context,
                attachments=attachments,
            )
            repository.update_chat_task_state(chat_id, user_id, preparation.task_state)
            if not preparation.is_ready:
                payload = _specialist_input_needed_payload(spec, preparation)
                repository.complete_agent_run(
                    run.run_id,
                    user_id,
                    status="need_user_input",
                    result_summary=payload["summary_text"],
                )
                # F4：保存部分输入快照，使 need_user_input 的运行也可一键重试。
                repository.store_agent_run_request(
                    run.run_id,
                    user_id,
                    {
                        "partial_input": True,
                        "user_query": body.message,
                        "context_refs": list(body.context_refs),
                        "attachments": resolved_body.attachments,
                    },
                )
                repository.append_chat_message(
                    chat_id,
                    user_id,
                    role="assistant",
                    content=payload["summary_text"],
                    source_type=chat.agent_key,
                    display_result=payload,
                    agent_run_id=run.run_id,
                )
                session.commit()
                return {**payload, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "specialist"}
            agent_request = build_direct_agent_request(
                spec,
                user_query=body.message,
                session_id=f"chat-{chat_id}",
                project_context=project_context,
                selected_context=selected_context,
                attachments=attachments,
                prepared_inputs=preparation.task_state["fields"],
            )
            repository.store_agent_run_request(run.run_id, user_id, agent_request.model_dump(mode="json"))
            # The user message, readiness state and running record are durable
            # before the slow provider boundary.  Result writes start a new,
            # short transaction after the call returns.
            session.commit()
            run_persisted = True
            if request.headers.get("X-Zhiyan-Background") == "1":
                request.app.state.background_run_executor.submit(
                    execute_specialist_run,
                    session_factory=request.app.state.session_factory,
                    client_lease_factory=request.app.state.demo_agent_client_lease_factory,
                    run_id=run.run_id,
                    chat_id=chat_id,
                    owner_user_id=user_id,
                    agent_key=chat.agent_key,
                    agent_request=agent_request,
                    project_backed=bool(chat.project_id),
                    timeout_seconds=_agent_execution_timeout(request.app.state.settings, chat.agent_key),
                )
                return {
                    "agent_key": spec.key,
                    "agent_title": spec.title,
                    "call_state": "queued",
                    "response_status": "queued",
                    "summary_text": "任务已进入后台执行，可继续使用页面；完成后会自动恢复对话。",
                    "run_id": run.run_id,
                    "chat_id": chat_id,
                    "execution_target": "specialist",
                    "trace_persisted": False,
                }
            repository.start_agent_run(run.run_id, user_id)
            session.commit()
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
            completed_record = repository.complete_agent_run(run.run_id, user_id, status=status, result_summary=payload.get("summary_text"), request_id=agent_request.request_id, trace_id=agent_request.trace_id, failure_category=payload.get("failure_category"), http_status=payload.get("http_status"))
            if completed_record is not None:
                # P035：运行起止时间并入展示载荷，历史渲染同样显示"耗时 · 完成于"。
                payload["run_timing"] = {
                    "started_at": completed_record.started_at.isoformat() if completed_record.started_at else None,
                    "completed_at": completed_record.completed_at.isoformat() if completed_record.completed_at else None,
                }
                # F4：重试谱系随产物展示（前端在 meta 标注"重试 #N"）。
                payload["attempt_no"] = completed_record.attempt_no
                payload["retry_of_run_id"] = completed_record.retry_of_run_id
            repository.append_chat_message(chat_id, user_id, role="assistant", content=payload.get("summary_text") or "专业 Agent 已返回结构化结果。", source_type=chat.agent_key, display_result=payload, agent_run_id=run.run_id)
            session.commit()
            return {**payload, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "specialist"}
        except Exception:
            logger.exception("specialist chat preparation or execution failed")
            session.rollback()
            if run_persisted:
                failure_text = "专业 Agent 本次执行未完成，请检查输入后重试。"
                try:
                    repository.complete_agent_run(
                        run.run_id,
                        user_id,
                        status="failed",
                        result_summary=failure_text,
                        failure_category="execution_error",
                    )
                    repository.append_chat_message(
                        chat_id,
                        user_id,
                        role="assistant",
                        content=failure_text,
                        source_type=chat.agent_key,
                        agent_run_id=run.run_id,
                    )
                    session.commit()
                except Exception:
                    session.rollback()
            return JSONResponse(status_code=502, content={"error": "specialist_execution_failed"})

    @router.post("/chats/{chat_id}/run/stream", response_model=None)
    def run_chat_stream(chat_id: str, body: ChatRunRequest, request: Request, session: Session = Depends(get_database_session)) -> StreamingResponse | JSONResponse:
        """F1：流式运行端点（SSE）。

        准备与落库逻辑与 run_chat 保持一致（用户消息、运行记录、请求快照同一套）；
        specialist 执行放在工作线程，星辰 SSE 的过程文本帧经 stream_sink → 队列增量
        转发给前端；终帧到达后走既有完整解析链落库（complete_agent_run /
        append_chat_message 与同步路径一致）。未开启 streamOutput 的工作流由适配层
        优雅回退为一次性完整响应（无增量帧、不报错）。Spark 自由文本不走增量转发，
        在本端点内同步执行并以单个 final 帧返回（行为与 /run 完全一致）。
        """
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        if user_id is None:
            return JSONResponse(status_code=401, content={"error": "authentication_required"})
        repository = ProjectMemoryRepository(session)
        chat = repository.get_chat(chat_id, user_id)
        if chat is None:
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        user_attachments_meta = [
            {"name": str(item.get("name") or item.get("file_name") or "附件")}
            for item in (body.attachments or [])
            if isinstance(item, dict)
        ]
        repository.append_chat_message(
            chat_id,
            user_id,
            role="user",
            content=body.message,
            source_type="user",
            display_result={"attachments": user_attachments_meta} if user_attachments_meta else None,
        )
        selected_context: dict[str, Any] = {}
        attachments = body.attachments
        if chat.project_id:
            try:
                execution_context = repository.get_agent_execution_context(chat.project_id, body.context_refs)
                attachments = _resolve_project_file_attachments(repository, chat.project_id, body.attachments)
            except InvalidContextSelectionError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_context_selection"})
            except ValueError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_file_attachment"})
            if execution_context is not None:
                selected_context = execution_context.model_dump(mode="json")
        resolved_body = body.model_copy(update={"attachments": attachments})
        target = body.execution_target or _classify_execution_target(body.message, chat.agent_key)
        run = repository.create_agent_run(chat_id, user_id, execution_target=target, execution_mode="project_context" if chat.project_id else "direct", user_query=body.message, context_refs=body.context_refs)
        if run is None:
            session.rollback()
            return JSONResponse(status_code=404, content={"error": "chat_not_found"})
        stream_headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

        if target == "spark":
            # Spark 保持同步执行（路径不动），以单个 final 帧返回，行为与 /run 一致。
            spark_context = ContextAssembler(repository).for_chat(
                chat.chat_id, user_id, current_question=body.message, context_refs=body.context_refs, project_id=chat.project_id,
            )
            session.commit()
            result = _run_spark_for_chat(resolved_body, chat, request, spark_context)
            spark_ok = bool(result.get("content"))
            completed_record = repository.complete_agent_run(run.run_id, user_id, status="success" if spark_ok else "failed", result_summary=result.get("content"), failure_category=result.get("failure_category"), http_status=result.get("http_status"))
            if spark_ok:
                repository.append_chat_message(chat_id, user_id, role="assistant", content=result["content"], source_type="spark", agent_run_id=run.run_id)
            session.commit()
            run_timing = None
            if completed_record is not None:
                run_timing = {
                    "started_at": completed_record.started_at.isoformat() if completed_record.started_at else None,
                    "completed_at": completed_record.completed_at.isoformat() if completed_record.completed_at else None,
                }
            final_payload = {**result, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "spark", "run_timing": run_timing}

            def generate_spark():
                yield _sse_frame({"type": "start", "run_id": run.run_id, "agent_key": chat.agent_key, "attempt_no": 1})
                yield _sse_frame({"type": "final", "payload": final_payload, "chat_id": chat_id, "run_id": run.run_id})

            return StreamingResponse(generate_spark(), media_type="text/event-stream", headers=stream_headers)

        spec = get_demo_agent_spec(chat.agent_key)
        if spec is None:
            session.rollback()
            return JSONResponse(status_code=422, content={"error": "unsupported_agent"})
        try:
            project_context = repository.get_project_context(chat.project_id) if chat.project_id else None
            preparation = prepare_specialist_task(
                agent_key=chat.agent_key,
                user_message=body.message,
                previous_state=chat.task_state,
                project_context=project_context,
                selected_context=selected_context,
                attachments=attachments,
            )
            repository.update_chat_task_state(chat_id, user_id, preparation.task_state)
            if not preparation.is_ready:
                payload = _specialist_input_needed_payload(spec, preparation)
                repository.complete_agent_run(run.run_id, user_id, status="need_user_input", result_summary=payload["summary_text"])
                # P052：流式路径的 need_user_input 分支补落库——与同步路径（:462）对齐，
                # 否则刷新后失败提示消失、用户消息成为孤立气泡。
                repository.append_chat_message(chat_id, user_id, role="assistant", content=payload.get("summary_text") or "专业 Agent 需要补充输入。", source_type=chat.agent_key, display_result=payload, agent_run_id=run.run_id)
                repository.store_agent_run_request(
                    run.run_id,
                    user_id,
                    {"partial_input": True, "user_query": body.message, "context_refs": list(body.context_refs), "attachments": resolved_body.attachments},
                )
                session.commit()
                final_payload = {**payload, "chat_id": chat_id, "run_id": run.run_id, "execution_target": "specialist", "attempt_no": run.attempt_no}

                def generate_need_input():
                    yield _sse_frame({"type": "start", "run_id": run.run_id, "agent_key": chat.agent_key, "attempt_no": run.attempt_no})
                    yield _sse_frame({"type": "final", "payload": final_payload, "chat_id": chat_id, "run_id": run.run_id})

                return StreamingResponse(generate_need_input(), media_type="text/event-stream", headers=stream_headers)
            agent_request = build_direct_agent_request(
                spec,
                user_query=body.message,
                session_id=f"chat-{chat_id}",
                project_context=project_context,
                selected_context=selected_context,
                attachments=attachments,
                prepared_inputs=preparation.task_state["fields"],
            )
            repository.store_agent_run_request(run.run_id, user_id, agent_request.model_dump(mode="json"))
            session.commit()
        except Exception:
            logger.exception("streaming specialist preparation failed")
            session.rollback()
            return JSONResponse(status_code=502, content={"error": "specialist_execution_failed"})
        repository.start_agent_run(run.run_id, user_id)
        session.commit()
        frame_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        holder: dict[str, Any] = {}

        def sink(text: str) -> None:
            frame_queue.put(("delta", text))

        worker = threading.Thread(
            target=execute_specialist_run,
            kwargs={
                "session_factory": request.app.state.session_factory,
                "client_lease_factory": request.app.state.demo_agent_client_lease_factory,
                "run_id": run.run_id,
                "chat_id": chat_id,
                "owner_user_id": user_id,
                "agent_key": chat.agent_key,
                "agent_request": agent_request,
                "project_backed": bool(chat.project_id),
                "timeout_seconds": _agent_execution_timeout(request.app.state.settings, chat.agent_key),
                "stream_sink": sink,
                "result_holder": holder,
            },
            name=f"zhiyan-stream-{run.run_id}",
        )
        worker.start()

        def generate_stream():
            yield _sse_frame({"type": "start", "run_id": run.run_id, "agent_key": chat.agent_key, "attempt_no": run.attempt_no})
            while worker.is_alive():
                try:
                    _, text = frame_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                yield _sse_frame({"type": "delta", "text": text})
            while True:
                try:
                    _, text = frame_queue.get_nowait()
                except queue.Empty:
                    break
                yield _sse_frame({"type": "delta", "text": text})
            payload = holder.get("payload")
            if payload is None:
                payload = {
                    "agent_key": chat.agent_key, "call_state": "failed", "response_status": "failed",
                    "summary_text": "流式执行未返回结果，请刷新页面后查看运行记录。",
                    "artifacts": [], "evidence": [], "warnings": [], "errors": [],
                }
            yield _sse_frame({"type": "final", "payload": payload, "chat_id": chat_id, "run_id": run.run_id})

        return StreamingResponse(generate_stream(), media_type="text/event-stream", headers=stream_headers)

    @router.post("/complete", response_model=None)
    def complete(
        body: ChatRequest,
        request: Request,
        session: Session = Depends(get_database_session),
    ) -> JSONResponse | dict:
        settings = request.app.state.settings
        system = SPARK_IDENTITY_SYSTEM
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

    # F2：产物导出已抽为独立工厂 create_runs_router()，由 main.py 无前缀直挂 app，
    # 保持任务单约定的 /api/runs/{run_id}/export.md 路径。（P052：原先在带
    # prefix="/api/chat" 的父 router 上 include，FastAPI 未正确挂载导致 404。）
    return router


def create_runs_router() -> APIRouter:
    """P052：产物导出路由——无前缀，注册后路径即 /api/runs/{run_id}/export.md。"""
    runs_router = APIRouter(tags=["chat"], dependencies=[Depends(require_current_user)])

    @runs_router.get("/api/runs/{run_id}/export.md", response_model=None)
    def export_run_markdown(run_id: str, request: Request, session: Session = Depends(get_database_session)) -> Response | JSONResponse:
        """Render one owned run's artifacts as a downloadable Markdown document (read-only)."""
        user = getattr(request.state, "current_user", None)
        user_id = user.id if user is not None else session.scalar(select(User.id).order_by(User.id))
        repository = ProjectMemoryRepository(session)
        run = repository.get_agent_run(run_id, user_id)
        if run is None:
            return JSONResponse(status_code=404, content={"error": "agent_run_not_found"})
        payload = repository.get_assistant_payload_by_run(run_id, user_id)
        if not payload:
            return JSONResponse(status_code=404, content={"error": "run_payload_not_found"})
        markdown = render_run_markdown(payload, run_id=run_id)
        run_tail = run_id.rsplit("-", 1)[-1]
        agent_key = str(payload.get("agent_key") or getattr(run, "agent_key", "") or "agent").upper()
        filename = f"{agent_key}-{run_tail}.md"
        return Response(
            content=markdown,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return runs_router


def _chat_payload(chat: Any) -> dict[str, Any]:
    return {
        "chat_id": chat.chat_id,
        "owner_user_id": chat.owner_user_id,
        "project_id": chat.project_id,
        "agent_key": chat.agent_key,
        "title": chat.title,
        "status": chat.status,
        "task_state": chat.task_state,
        "task_state_version": chat.task_state_version,
        "created_at": chat.created_at.isoformat(),
        "updated_at": chat.updated_at.isoformat(),
    }


def _sse_frame(obj: dict[str, Any]) -> str:
    """F1：Encode one SSE data frame for the streaming run endpoint."""
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _extract_source_file_ids(context_refs_json: str | None) -> list[str]:
    """P057：从运行请求的上下文引用中提取 FILE-* 标识（去重保序），供聊天卡片溯源徽章展示。"""
    if not context_refs_json:
        return []
    try:
        refs = json.loads(context_refs_json)
    except (ValueError, TypeError):
        return []
    found: list[str] = []

    def _walk(value: Any) -> None:
        if isinstance(value, str):
            if re.match(r"^FILE-[A-Za-z0-9-]{1,48}$", value) and value not in found:
                found.append(value)
        elif isinstance(value, list):
            for item in value:
                _walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                _walk(item)

    _walk(refs)
    return found


def _agent_run_payload(run: Any) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "chat_id": run.chat_id,
        "agent_key": run.agent_key,
        "execution_target": run.execution_target,
        "execution_mode": run.execution_mode,
        "retry_of_run_id": run.retry_of_run_id,
        "attempt_no": run.attempt_no,
        "status": run.status,
        "result_summary": run.result_summary,
        "failure_category": run.failure_category,
        "http_status": run.http_status,
        "request_id": run.request_id,
        "trace_id": run.trace_id,
        "source_file_ids": _extract_source_file_ids(getattr(run, "context_refs_json", None)),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "created_at": run.created_at.isoformat(),
        "updated_at": run.updated_at.isoformat(),
    }


def _retry_from_partial_input(retry: Any, snapshot: dict[str, Any], chat_id: str, user_id: int, request: Request, session: Session) -> JSONResponse | dict:
    """F4：need_user_input 的重试——用原输入重新走"准备 + 执行"链路。

    attempt_no 已在 retry_agent_run 中对新建 run 递增；若再次缺输入，则如实返回
    need_user_input 并保留部分快照，供用户补齐后再试。
    """
    repository = ProjectMemoryRepository(session)
    chat = repository.get_chat(chat_id, user_id)
    if chat is None:
        session.rollback()
        return JSONResponse(status_code=404, content={"error": "chat_not_found"})
    spec = get_demo_agent_spec(chat.agent_key)
    if spec is None:
        session.rollback()
        return JSONResponse(status_code=422, content={"error": "unsupported_agent"})
    message = str(snapshot.get("user_query") or "").strip()
    context_refs = [str(ref) for ref in (snapshot.get("context_refs") or [])]
    attachments = [item for item in (snapshot.get("attachments") or []) if isinstance(item, dict)]
    if not message:
        session.rollback()
        return JSONResponse(status_code=422, content={"error": "run_request_unavailable"})
    try:
        project_context = repository.get_project_context(chat.project_id) if chat.project_id else None
        preparation = prepare_specialist_task(
            agent_key=chat.agent_key,
            user_message=message,
            previous_state=chat.task_state,
            project_context=project_context,
            selected_context={},
            attachments=attachments,
        )
        repository.update_chat_task_state(chat_id, user_id, preparation.task_state)
        if not preparation.is_ready:
            payload = _specialist_input_needed_payload(spec, preparation)
            repository.complete_agent_run(
                retry.run_id,
                user_id,
                status="need_user_input",
                result_summary=payload["summary_text"],
            )
            repository.store_agent_run_request(retry.run_id, user_id, snapshot)
            session.commit()
            return {**payload, "chat_id": chat_id, "run_id": retry.run_id, "execution_target": "specialist", "attempt_no": retry.attempt_no, "retry_of_run_id": retry.retry_of_run_id}
        selected_context: dict[str, Any] = {}
        if chat.project_id:
            try:
                execution_context = repository.get_agent_execution_context(chat.project_id, context_refs)
                selected_context = execution_context.model_dump(mode="json")
            except InvalidContextSelectionError:
                session.rollback()
                return JSONResponse(status_code=422, content={"error": "invalid_context_selection"})
        agent_request = build_direct_agent_request(
            spec,
            user_query=message,
            session_id=f"chat-{chat_id}",
            project_context=project_context,
            selected_context=selected_context,
            attachments=attachments,
            prepared_inputs=preparation.task_state["fields"],
        )
    except Exception:
        logger.exception("F4 partial retry preparation failed")
        session.rollback()
        return JSONResponse(status_code=422, content={"error": "run_request_unavailable"})
    repository.store_agent_run_request(retry.run_id, user_id, agent_request.model_dump(mode="json"))
    session.commit()
    request.app.state.background_run_executor.submit(
        execute_specialist_run,
        session_factory=request.app.state.session_factory,
        client_lease_factory=request.app.state.demo_agent_client_lease_factory,
        run_id=retry.run_id,
        chat_id=chat_id,
        owner_user_id=user_id,
        agent_key=chat.agent_key,
        agent_request=agent_request,
        project_backed=bool(chat.project_id),
        timeout_seconds=_agent_execution_timeout(request.app.state.settings, chat.agent_key),
    )
    return {"run": _agent_run_payload(retry)}


def _agent_execution_timeout(settings: Any, agent_key: str) -> int:
    return int(getattr(settings, f"{agent_key}_execution_timeout_seconds", 180))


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


def _run_spark_for_chat(body: ChatRunRequest, chat: Any, request: Request, context_messages: list[dict[str, str]]) -> dict[str, Any]:
    settings = request.app.state.settings
    attachment_parts: list[str] = []
    for item in body.attachments:
        if item.get("content"):
            attachment_parts.append(f"【附件：{item.get('name', '未命名')}】\n{str(item['content'])[:30000]}")
        elif item.get("file_id"):
            parsed = item.get("parsed") if isinstance(item.get("parsed"), dict) else {}
            attachment_parts.append(
                f"【项目文件：{item.get('name', '未命名')}；ID：{item['file_id']}】\n"
                + json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))[:30000]
            )
    attachment_text = "\n\n".join(attachment_parts)
    user_content = body.message + (("\n\n请结合以下附件内容回答：\n" + attachment_text) if attachment_text else "")
    system = SPARK_IDENTITY_SYSTEM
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


def _specialist_input_needed_payload(spec: Any, preparation: Any) -> dict[str, Any]:
    """Return a browser-safe local readiness result without calling a provider."""
    questions = list(preparation.questions)
    return {
        "agent_key": spec.key,
        "agent_title": spec.title,
        "call_state": "not_called",
        "failure_category": None,
        "http_status": None,
        "response_status": "need_user_input",
        "summary_text": preparation.summary_text,
        "artifacts": [],
        "evidence": [],
        "warnings": [],
        "questions": questions,
        "errors": [
            {
                "error_code": "E101_MISSING_REQUIRED_FIELD",
                "message": f"请补充：{item['label']}",
                "field": item["field"],
                "recoverable": True,
                "suggested_action": item["placeholder"],
            }
            for item in questions
        ],
        "artifact_count": 0,
        "evidence_count": 0,
        "memory_update_count": 0,
        "new_pending_count": 0,
        "trace_persisted": False,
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
    # P022：项目资料是项目级背景、始终生效——不再依赖 project-profile /
    # project-background 引用分支（原先只处理两个 ref，constraints 与 objective
    # 悬空）。这里与专业 Agent 的 get_project_context 行为统一为无条件注入；
    # 携带旧 ref 的调用也只会注入一次，不会重复。
    if project.research_topic is not None:
        context_payload["research_topic"] = project.research_topic
    if project.research_objective is not None:
        context_payload["research_objective"] = project.research_objective
    if project.research_constraints_json:
        context_payload["research_constraints"] = project.research_constraints_json
    if project.research_background is not None:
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
