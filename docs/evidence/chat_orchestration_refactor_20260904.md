# 会话与 Agent 编排重构记录（2026-09-04）

## 已实现

- 新增 `chats`、`chat_messages`、`agent_runs` 三张增量表；旧 `agent_tasks` 及其历史消息保留，并在迁移 `r3_01_chats` 中回填。
- 项目 Chat 与非项目 Chat 统一使用 `CHT-*` 会话标识，消息使用 `MSG-*`，每次执行使用 `RUN-*`。
- 新增 `/api/chat/chats`、`/api/chat/chats/{chat_id}`、`/api/chat/chats/{chat_id}/messages` 与 `/api/chat/chats/{chat_id}/run`。
- 专业 Agent 使用直接请求构造器，不再要求 AG01→AG04 顺序；显式项目资料仍通过 `context_refs` 选择。
- 解释性追问走 Spark，服务器端从同一 Chat 的历史安全消息恢复上下文。
- 专业项目调用仍由 AG00 执行服务记录 Trace，并将 MemoryUpdate 暂存为待确认更新；非项目调用不产生正式项目写入或 Trace。
- 上下文装配器采用单一字符预算，优先保留当前问题、上一轮安全结果、近期对话和明确选择的项目资料。

## 离线验证

```text
python -m pytest -q tests/unit/test_chat_conversation_model.py tests/unit/test_chat_orchestration.py
6 passed

python -m pytest -q tests/integration/test_projectmemory_migration.py
3 passed

node --check app/static/js/app.js
通过
```

全量测试当前 `213 passed, 1 failed`；唯一失败为既有测试依赖缺失的仓库根文件 `AG04.py`，与本次会话重构无关。

## 安全边界

新会话表和浏览器返回值仅保存 allow-list 脱敏结果；不会保存供应商 envelope、鉴权字段或原始请求/响应正文。未执行真实 Agent、Spark、云端部署或 Git commit。
