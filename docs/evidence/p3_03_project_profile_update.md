# P3-3：用户补充研究信息与版本审计

## 范围

本轮只允许用户通过内部 `ProjectProfileUpdate` 明确补充或替换项目头字段：`research_topic`、`research_background`、`research_objective`、`research_constraints`。这不是 Agent `memory_updates`，不会创建 `pending_updates`，也不进入确认/拒绝流程。

未提供字段保持原值；显式 `null` 不能用于清空字段。字符串与约束项必须非空白，且至少要提供一个更新字段。

## 版本与审计

`base_project_version` 必须严格匹配当前项目版本。成功且有实际变更时，项目版本递增一次、更新时间更新一次，并写入 `project_objects.version_history`。VersionRecord 使用公共 Schema 序列化，`change_type` 固定为 `update_project_profile`，`changed_object_ids` 固定为空数组，摘要仅列出字段名而不保存用户全文。

同值更新是明确 no-op：不改时间、不递增版本、不生成 VersionRecord。Repository 只 `flush()`，调用方可回滚项目头和审计记录。

## 未实现边界

未实现 FastAPI 路由、Router 串联、AG01 调用、Trace、网络访问或任何数据库迁移；未改动既有确认/拒绝逻辑。

## 验证

测试只使用临时 Alembic-migrated SQLite 和脱敏固定数据，不读取 `.env`、不使用真实数据库或真实凭证。

- `python -m pytest tests/unit -q`：75 passed
- `python -m pytest tests/integration -q`：7 passed
- `python -m pytest -q`：90 passed，1 个既有第三方弃用警告
- `git diff --check`：通过
