# P3-2：会话归一化与项目新建/恢复编排

## 固定优先级

`resolve_project_context()` 按以下顺序解析项目：

1. 有显式 `project_id` 时只查询该项目；存在则绑定当前会话，缺失则返回 `E200_PROJECT_NOT_FOUND`，不新建项目也不改动会话绑定；
2. 无显式项目时，按 `session_id` 恢复既有绑定，并更新会话活动时间；
3. 无项目且无会话绑定时，创建一个研究主题、背景、目标均为 `null` 的空项目并绑定会话。

成功路径均返回 `ResearchProjectContext` 和 `ProjectContextSnapshot`。入口模型 `Ag00UserInput` 对应第 27.1 节，且拒绝空白 `user_query` 与 `session_id`。

## 会话与事务边界

会话绑定只保存 `project_id` 与既有 `state_json`，不会保存用户原始对话、密钥或 API 配置。更新绑定时保留原 `state_json`，仅更新时间字段。Repository 和 Service 不调用 `commit()`；调用方 `rollback()` 可一并撤销新项目与会话绑定。

## 未实现项

未调用 Router、星火、AG01—AG04 或网络；未构造 AgentRequest，未读写对象、待确认项或 Trace，未新增迁移、路由或页面。

## 验证

测试使用临时 Alembic-migrated SQLite 和脱敏固定数据，不使用真实 `.env` 或 `data/zhiyan.db`。

- `python -m pytest tests/unit/test_context_resolution.py -q`：6 passed
- `python -m pytest tests/integration/test_context_resolution_migration.py -q`：1 passed
- `python -m pytest -q`：78 passed，1 个既有第三方弃用警告
- `git diff --check`：通过
