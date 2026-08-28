# P4-4：AG00 执行服务、脱敏 Trace 与合法 MemoryUpdate 暂存

## 范围

新增 AG00 内部执行服务：调用已注入的 P4-2 AG01 适配器结果、以公共合同 JSON 写入 `agent_traces`，并仅在严格门槛满足时调用既有 `stage_memory_updates(...)`。本轮测试仅使用离线静态适配器结果与临时 SQLite。

## Trace 映射与安全边界

- `trace_id`、`request_id`、`project_id` 来自已校验 `AgentRequest`；
- `request_json` 与合法响应的 `response_json` 分别由 Pydantic 模型以 JSON 语义序列化后存储；
- 适配器失败时不保存外层供应商响应，仅保存调用状态与公共错误码列表的结构化摘要；
- 不保存鉴权信息、密钥、Flow ID、端点、HTTP headers 或供应商 envelope；
- 仅 `flush()`，调用方决定 `commit()` 或 `rollback()`。

## 暂存门槛

仅当适配器调用状态为 `success`、响应已校验、响应状态为 `success` 或 `partial_success`、`memory_updates` 非空，且响应项目与请求项目、每条更新版本与请求版本均一致时，才暂存为 `pending`。暂存位于 savepoint；版本冲突或重复 ID 不会回滚已经写入的 Trace。

不写 `project_objects`，不递增 `project_version`，不执行确认、拒绝或 VersionRecord 写入。

## 验证

- `python -m pytest tests/unit -q`：96 passed，1 个既有第三方弃用警告；
- `python -m pytest tests/contract -q`：18 passed；
- `python -m pytest tests/integration -q`：8 passed；
- `python -m pytest -q`：122 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过。

所有新增调用路径为离线 Mock/静态测试；这不是 AG01 真实 Demo 成功证据。
