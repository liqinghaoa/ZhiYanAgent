# P2-4：待确认 MemoryUpdate 的确认与拒绝事务

## 范围

本轮在既有 `pending_updates` 与 `project_objects` 表之上实现单条待确认更新的确认和拒绝事务：

- `confirm_pending_update`
- `reject_pending_update`

没有修改公共 Schema、ORM 模型、数据库迁移或表结构。

## 确认事务

确认只接受仍为 `pending` 的已校验 `MemoryUpdate`。仓储会重新按公共 `MemoryUpdate` Schema 校验暂存 JSON，并依次检查项目版本、`append` 操作、受支持集合、目标 ID 一致性与正式对象唯一性。通过后，在同一 Session 中写入一个正式对象和一条 `VersionRecord`，递增项目版本，最后将待确认项标记为 `confirmed`。

所有写入只执行 `flush()`，不执行 `commit()`；调用方 `rollback()` 可同时撤销对象、VersionRecord、项目版本和待确认项状态。

## 拒绝事务

拒绝仅将仍为 `pending` 的记录标记为 `rejected`，写入处理时间、处理人和可选说明。拒绝不写入 `project_objects`、不生成 `VersionRecord`，也不改变项目版本。

## 支持边界与阻断

本轮仅确认 `append` 操作，且仅支持：`sources`、`evidence`、`claims`、`research_questions`、`candidate_innovations`。其他操作或集合、版本冲突、目标 ID 不一致、对象 ID 重复以及对已处理记录的再次处理都会明确失败，原待确认记录保持既有状态。

未实现：批量确认、复杂操作、物理删除、Trace、会话、FastAPI 路由、Router、页面与 AG01 调用。

## 验证

已运行：

- `python -m pytest tests/unit/test_pending_update_decisions.py -q`：8 passed
- `python -m pytest tests/integration/test_pending_update_decisions_migration.py -q`：1 passed
- `python -m pytest -q`：53 passed，1 个既有第三方弃用警告
- `git diff --check`：通过

测试仅使用临时 SQLite 数据库和脱敏固定数据，不使用真实项目数据库、`.env` 或网络。
