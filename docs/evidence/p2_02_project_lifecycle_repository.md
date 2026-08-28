# P2-2 ProjectMemory 项目生命周期 Repository 验证记录

## 本轮实现

实现同步 `ProjectMemoryRepository` 的四个方法：

- `create_project(...)`：仅向 `projects` 添加记录并 `flush()`，不提交事务；
- `get_project_context(project_id)`：映射为完整的 `ResearchProjectContext`；
- `get_project_summary(project_id)`：仅返回项目 ID、版本、阶段、状态、名称、主题和更新时间；
- `get_context_snapshot(project_id)`：映射为第 15.2 节固定字段，且不读取 `project_objects`。

`generate_project_id()` 生成本地 `PRJ-YYYYMMDD-HHMMSS-XXXXXX` 格式 ID。数据库主键仍是
最终重复保障。

## 公共上下文映射

新增并导出 `ResearchProjectContext` 与 `ProjectContextSnapshot`。新项目固定为
`project_version=1`、`project_stage="new"`、`project_status="active"`。研究主题、背景和
目标未知时保持 SQL/Pydantic `null`。对象集合、引用、相关对象、待确认项与证据图均为
空值；本轮不伪造对象内容。

## 验证结果

```powershell
python -m pytest tests/unit/test_project_repository.py -q
# 6 passed in 1.03s

python -m pytest tests/integration/test_project_repository_migration.py -q
# 1 passed in 0.59s

python -m pytest -q
# 37 passed, 1 warning in 1.90s
```

全量测试中的一个警告来自既有 FastAPI TestClient 依赖弃用提示。

## 明确未实现项

未实现 `project_objects` 读写、待确认更新、确认/拒绝、版本递增或冲突处理、Trace、会话状态、
FastAPI 路由、AG01 调用、Router 或页面。本记录不包含真实项目内容、数据库 URL、`.env`
内容或任何密钥。
