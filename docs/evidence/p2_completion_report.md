## 当前阶段

P2：ProjectMemory 最小本地持久化闭环。

## 当前版本/提交号

基线提交为 `3ceade8`（P2-4）；P2-5 工作区变更尚未提交。

## 已实现功能

- P2-1：ProjectMemory SQLite 表、约束与 Alembic 迁移；
- P2-1.1：新项目三项研究字段允许 SQL `NULL`；
- P2-2：项目创建、上下文、摘要与快照 Repository；
- P2-3：已校验 MemoryUpdate 的原子暂存与待确认读取；
- P2-4：单条 `append` 更新的确认/拒绝、正式对象和 VersionRecord 写入；
- P2-5：正式对象只读查询、项目回顾和 P2 最小闭环回归。

## 真实 API / 数据库 /页面证据

SQLite 与 Alembic 迁移已由自动化测试使用临时数据库验证。AG01 尚未接入自建 AG00；当前闭环仅为本地 Repository 级回归，不能表述为正式 Demo 成功证据。未实现页面。

## 自动化与手工测试结果

P2-5 验证结果：单元测试 5 passed、迁移集成测试 1 passed、全量测试 59 passed（另有 1 个既有第三方弃用警告）。当前与 P2 相关的测试均使用脱敏固定数据和临时 SQLite 数据库。

## 已知限制和受控阻断功能

未实现 AG01/其他 Agent 集成、Router、FastAPI 业务路由、Trace、会话、批量确认、复杂 MemoryUpdate 操作、项目对象更新/删除或页面。确认流程仅允许五个受支持集合的 `append`。

## 对团队成员的依赖

后续 AG00/API 层应在调用专业 Agent 前校验项目输入，并负责把内部异常映射到公共错误合同；Agent 适配与路由任务需复用已建立的 Settings、Schema 和 Repository 事务边界。

## 是否满足进入下一阶段门槛

在 P2-5 的全量测试、静态 diff 检查和工作区检查通过后，P2 的本地持久化最小闭环可验收并可作为下一阶段的基础；这不等同于真实 AG01 端到端 Demo 已完成。
