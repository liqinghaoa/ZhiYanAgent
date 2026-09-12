# P2-3 待确认 MemoryUpdate 暂存 Repository 验证记录

## 暂存边界

`stage_memory_updates()` 只接受已校验的 `MemoryUpdate` 对象，并仅写入
`pending_updates`。每条记录保留 `update_id`、项目版本、来源 Agent、创建时间，以及
`MemoryUpdate` 的 JSON 语义；内部 `processing_status` 强制为 `pending`，三个处理字段保持
SQL `NULL`。即使公共对象的 `requires_confirmation` 为 `false`，本轮也只暂存，不写入
`project_objects`。

## 一致性与事务

- 项目不存在、输入不是 `MemoryUpdate`、版本不一致、批次内重复 ID 或数据库中已存在 ID 时，
  暂存被拒绝；
- 全部校验先于 `add_all + flush`，版本不匹配批次不会留下部分记录；
- Repository 不调用 `commit()`；调用方可用 `rollback()` 撤销暂存；
- 查询只读取当前项目、当前 `pending` 状态的记录，顺序为 `created_at`、`update_id` 升序。

## 验证结果

```powershell
python -m pytest tests/unit/test_pending_updates_repository.py -q
# 6 passed in 1.15s

python -m pytest tests/integration/test_pending_updates_repository_migration.py -q
# 1 passed in 0.62s

python -m pytest -q
# 44 passed, 1 warning
```

全量测试中的一个警告来自既有 FastAPI TestClient 依赖弃用提示。

## 明确未实现项

未实现确认、拒绝、处理状态变更、正式对象写入、版本递增、Trace、会话、FastAPI 路由、AG01
调用、Router 或页面。本记录不包含真实项目内容、数据库 URL、`.env` 内容或任何密钥。
