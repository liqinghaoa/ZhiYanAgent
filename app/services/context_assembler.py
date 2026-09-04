"""Bounded, safe context assembly for Spark and direct specialist chats."""

from __future__ import annotations

import json
from typing import Any, Sequence

from app.persistence.repositories import ChatMessageRecord, FormalProjectObject, ProjectMemoryRepository


DEFAULT_BUDGET = 24000


def compact_safe_value(value: Any, *, limit: int = 8000, depth: int = 0) -> Any:
    """Copy JSON-like values while removing credential/vendor-shaped fields."""
    blocked = {"api_key", "api_secret", "authorization", "password", "token", "secret", "vendor_envelope", "request_json", "response_json"}
    if depth > 4:
        return None
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [compact_safe_value(item, limit=limit, depth=depth + 1) for item in value[:40]]
    if isinstance(value, dict):
        return {
            str(key): compact_safe_value(item, limit=limit, depth=depth + 1)
            for key, item in list(value.items())[:80]
            if str(key).lower() not in blocked
        }
    return str(value)[:limit]


def compact_result(display_result: dict[str, Any] | None, *, limit: int = 7000) -> str:
    if not isinstance(display_result, dict):
        return ""
    safe = compact_safe_value(display_result, limit=2000)
    text = json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
    return text[:limit]


class ContextAssembler:
    """Assemble one globally bounded message list in deterministic priority order."""

    def __init__(self, repository: ProjectMemoryRepository, *, budget: int = DEFAULT_BUDGET) -> None:
        self.repository = repository
        self.budget = max(8000, min(int(budget), 32000))

    def for_chat(
        self,
        chat_id: str,
        owner_user_id: int,
        *,
        current_question: str,
        context_refs: Sequence[str] = (),
        project_id: str | None = None,
    ) -> list[dict[str, str]]:
        """Return system/history messages without raw envelopes or pending writes."""
        remaining = self.budget
        messages: list[dict[str, str]] = []
        chat_messages = self.repository.list_chat_messages(chat_id, owner_user_id) or []
        # Previous specialist result has higher priority than older dialogue.
        for item in reversed(chat_messages):
            if item.role != "assistant" or not item.display_result:
                continue
            text = compact_result(item.display_result)
            if text:
                text = "上一轮专业 Agent 的安全结果摘要：\n" + text
                text = text[: min(len(text), 7500, remaining)]
                if text:
                    messages.append({"role": "system", "content": text})
                    remaining -= len(text)
                break
        # Recent dialogue, newest first then restore chronological order.
        history: list[dict[str, str]] = []
        last_role: str | None = None
        for index, item in enumerate(reversed(chat_messages[-16:])):
            text = item.content.strip()
            if not text:
                continue
            if index == 0 and item.role == "user":
                current = current_question.strip()
                if text == current or text.startswith(current + "\n\n附件："):
                    continue
            # Failed/retried browser submissions can leave several adjacent
            # user messages in the persisted chat.  Some provider gateways
            # reject such malformed role sequences with a generic HTTP 500.
            # Keep the newest message for each adjacent run and preserve the
            # normal user/assistant alternation sent to Spark.
            if item.role == last_role:
                continue
            text = text[-min(len(text), 4000, remaining):]
            if not text:
                continue
            history.append({"role": item.role, "content": text})
            last_role = item.role
            remaining -= len(text)
            if remaining <= 2000:
                break
        messages.extend(reversed(history))
        if project_id and context_refs:
            object_refs = [ref for ref in context_refs if not ref.startswith("project-")]
            selected = self.repository.get_objects_by_refs(project_id, object_refs) if object_refs else []
            context: dict[str, Any] = {"project_id": project_id, "selected_confirmed_objects": [
                {"object_id": item.object_id, "collection": item.object_collection, "content": compact_safe_value(item.object_json)}
                for item in selected
            ]}
            if "project-profile" in context_refs:
                project = self.repository.get_project_context(project_id)
                if project:
                    context.update({"research_topic": project.research_topic, "research_objective": project.research_objective})
            text = "用户明确选择的已确认项目上下文：\n" + json.dumps(context, ensure_ascii=False, separators=(",", ":"))
            text = text[: min(len(text), 7000, remaining)]
            if text:
                messages.insert(0, {"role": "system", "content": text})
                remaining -= len(text)
        return messages
