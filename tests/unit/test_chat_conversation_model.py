"""Offline coverage for the composable Chat/Message/Run persistence layer."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.persistence.database import create_database_engine, create_session_factory
from app.persistence.models import Chat, ChatMessage, User
from app.persistence.repositories import ProjectMemoryRepository
from app.services.context_assembler import ContextAssembler
from app.services.demo_agents import DirectAgentSourceRequiredError, build_direct_agent_request, get_demo_agent_spec


ROOT = Path(__file__).resolve().parents[2]


def upgraded(tmp_path: Path):
    url = f"sqlite:///{(tmp_path / 'chat-model.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["settings"] = Settings(DATABASE_URL=url, _env_file=None)
    command.upgrade(cfg, "head")
    engine = create_database_engine(url)
    return engine, create_session_factory(engine)


def test_non_project_chat_messages_and_runs_are_persisted_and_owned(tmp_path: Path) -> None:
    engine, factory = upgraded(tmp_path)
    try:
        with factory() as session:
            user = User(username="chat-user", password_hash="x", role="user", status="active")
            session.add(user)
            session.flush()
            repository = ProjectMemoryRepository(session)
            chat = repository.create_chat(user.id, "ag03", project_id=None, title="独立结果验证")
            assert chat.task_state["status"] == "draft"
            message = repository.append_chat_message(chat.chat_id, user.id, role="user", content="分析结果", source_type="user")
            run = repository.create_agent_run(chat.chat_id, user.id, execution_target="specialist", execution_mode="direct", user_query="分析结果", context_refs=[])
            assert message is not None and message.message_id.startswith("MSG-")
            assert run is not None and run.run_id.startswith("RUN-")
            repository.complete_agent_run(run.run_id, user.id, status="partial_success", result_summary="已完成")
            repository.update_chat_task_state(
                chat.chat_id,
                user.id,
                {"status": "need_user_input", "fields": {"analysis_mode": "descriptive"}, "pending_fields": ["structured_results"]},
            )
            session.commit()
            assert repository.get_chat(chat.chat_id, user.id).project_id is None
            assert repository.get_chat(chat.chat_id, user.id).task_state["pending_fields"] == ["structured_results"]
            assert len(repository.list_chat_messages(chat.chat_id, user.id) or []) == 1
            assert session.scalar(select(Chat).where(Chat.chat_id == chat.chat_id)) is not None
            assert session.scalar(select(ChatMessage).where(ChatMessage.chat_id == chat.chat_id)) is not None
    finally:
        engine.dispose()


def test_context_assembler_drops_sensitive_fields_and_keeps_result_summary(tmp_path: Path) -> None:
    engine, factory = upgraded(tmp_path)
    try:
        with factory() as session:
            user = User(username="context-user", password_hash="x", role="user", status="active")
            session.add(user)
            session.flush()
            repository = ProjectMemoryRepository(session)
            chat = repository.create_chat(user.id, "ag01", project_id=None, title="上下文")
            run = repository.create_agent_run(chat.chat_id, user.id, execution_target="specialist", execution_mode="direct", user_query="研究空白", context_refs=[])
            repository.append_chat_message(chat.chat_id, user.id, role="user", content="研究空白", source_type="user")
            repository.append_chat_message(chat.chat_id, user.id, role="assistant", content="已返回", source_type="ag01", agent_run_id=run.run_id, display_result={"summary_text": "安全摘要", "api_key": "hidden"})
            messages = ContextAssembler(repository).for_chat(chat.chat_id, user.id, current_question="什么意思？")
            text = "\n".join(item["content"] for item in messages)
            assert "安全摘要" in text
            assert "api_key" not in text
    finally:
        engine.dispose()


def test_direct_ag04_request_rejects_a_writing_instruction_without_sources() -> None:
    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    with pytest.raises(DirectAgentSourceRequiredError):
        build_direct_agent_request(spec, user_query="请整理这次实验的论文提纲", session_id="chat-session")


def test_direct_ag04_request_uses_only_the_explicitly_selected_source() -> None:
    spec = get_demo_agent_spec("ag04")
    assert spec is not None
    request = build_direct_agent_request(
        spec,
        user_query="请整理已确认结论的论文提纲",
        session_id="chat-session",
        selected_context={
            "selected_object_refs": {"result_ids": ["RES-001"]},
            "relevant_objects": {
                "results": [
                    {
                        "object_id": "RES-001",
                        "object_status": "user_confirmed",
                        "confirmation_status": "user_confirmed",
                    }
                ]
            },
        },
    )
    assert request.payload["source_object_ids"] == ["RES-001"]
    source = request.context_snapshot["relevant_objects"]["results"][0]
    assert source["result_id"] == "RES-001"
    assert source["object_status"] == "user_confirmed"
    assert "statement" not in source
