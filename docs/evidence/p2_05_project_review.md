# P2-5：ProjectMemory 正式对象查询与项目回顾

## 只读边界

本轮新增的 `get_objects()` 与 `get_project_review()` 只执行项目、正式对象和待确认更新的读取查询。两个方法不调用 `flush()`、`commit()`，也不改写 ORM 记录。

## 对象查询

`get_objects()` 对集合、对象状态和确认状态执行精确匹配，固定按 `created_at ASC, object_id ASC` 排序。默认排除 `version_history`；显式设置 `include_version_history=True` 时才返回 VersionRecord 审计对象。返回值是脱离 ORM 的内部只读对象，`object_json` 为结构化 JSON 副本。

## 项目回顾

`get_project_review()` 仅从持久化记录生成项目头信息、正式对象统计、待处理数和最新 VersionRecord。正式对象统计不将 `version_history` 审计对象计入；`pending_update_count` 只统计 `processing_status="pending"`。不生成 AI 文本摘要或研究结论。

## 验证

已运行 P2 生命周期回归：新建项目、暂存两条更新、确认一条、拒绝一条、查询正式对象、生成回顾。测试使用临时迁移 SQLite 和脱敏固定数据，不使用真实项目数据库、`.env`、网络或 AG01。

- `python -m pytest tests/unit/test_project_review_repository.py -q`：5 passed
- `python -m pytest tests/integration/test_project_review_repository_migration.py -q`：1 passed
- `python -m pytest -q`：59 passed，1 个既有第三方弃用警告
