# P2-1 ProjectMemory 关系型数据模型与迁移验证记录

## 范围

本轮创建五张内部 ProjectMemory 表及其 Alembic 迁移：

- `projects`：项目头信息、项目版本、研究摘要与隐私元数据；
- `project_objects`：正式科研对象的脱敏 JSON、状态、确认状态与对象版本；
- `pending_updates`：尚未写入正式对象的 `MemoryUpdate` 建议和内部处理审计；
- `agent_traces`：脱敏业务请求/响应的可追溯调用记录；
- `session_state`：AG00 会话与项目的最小关联状态。

所有 ProjectMemory 外键均使用 `RESTRICT`，不配置级联删除。`project_objects` 不含物理删除
字段；废弃或否定语义由公共合同中的状态保留。版本字段分别受 `>= 1` CHECK 约束，
`pending_updates.processing_status` 仅允许 `pending`、`confirmed`、`rejected`。

不存储 API Key、Secret、Authorization、签名或完整 HTTP Header；`request_json` 和
`response_json` 仅保留公共合同所定义的脱敏业务语义。

## 迁移与验证

- revision：`p2_01_projectmemory`；
- down revision：`p1_03_baseline`；
- 本地 `upgrade head` 后，重复执行保持幂等。

```powershell
python -m pytest tests/unit/test_projectmemory_models.py -q
# 5 passed in 0.72s

python -m pytest tests/integration/test_projectmemory_migration.py -q
# 1 passed in 0.52s

python -m pytest -q
# 29 passed, 1 warning in 1.11s

python -m alembic current
# p2_01_projectmemory (head)
```

全量测试中的一个警告来自既有 FastAPI TestClient 依赖弃用提示。

最终本地表清单：

```text
agent_traces
alembic_version
pending_updates
project_objects
projects
session_state
```

## 明确未实现项

未实现 Repository、Service、项目创建、正式写入、确认/拒绝处理、版本递增、AG01 调用或
API 路由。P2-1 仅提供可审计的表结构、索引、外键、迁移和测试。
