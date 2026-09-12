# P7：T01—T10 回归与三条网页 Demo 验收记录

## 测试环境

- 使用项目解释器运行全量离线回归：`189 passed, 1 warning`；
- 网页真实验收使用隔离 SQLite：`data/p7_03_web_demo_20260902.db`；
- 固定 Demo 项目：`PRJ-20260902-110825-592A6A`；
- 真实调用均由网页后端发起，每条 Agent 链路只记录一次受控调用，不自动重试。

## T01—T10

全量回归 `189 passed, 1 warning`。覆盖项目生命周期、确认状态机、版本冲突、输入安全、Agent 合同、适配器错误分类、AG01 执行 Trace 与网页路由。测试未访问真实网络，不读取 `.env`，警告来自 TestClient 依赖弃用提示。

## Demo A：AG01 研究洞察

- `call_state=success`，HTTP `200`，响应状态 `partial_success`；
- 产生 6 个 artifacts、1 条 evidence、9 条 MemoryUpdate，错误数为 0；
- 9 条更新经用户确认写入，项目版本 `2 → 3`；
- 固定输出为单一公开来源范围内的受限研究洞察，不代表领域级结论。

## Demo B：AG02 实验设计

- 修复后的固定输入执行 1 次真实项目关联调用；
- `call_state=success`，响应状态 `partial_success`；产生 5 个 artifacts、3 条 MemoryUpdate、1 条 warning、0 条 error；
- 3 条更新经用户确认写入，项目版本 `3 → 4`；
- 旧模板的 HTTP `504 / E302_SUBFLOW_FAILED` 保留为诊断记录，不计入成功调用。

## Demo C：AG03 结果验证与 AG04 学术产出

- 先将 24 条脱敏病例级 `demo_only` 结果暂存并确认写入，项目版本 `4 → 5`；
- AG03 真实项目关联调用 1 次：HTTP `200`、`call_state=success`、响应状态 `partial_success`，产生 3 个 artifacts、4 条 evidence、25 条 MemoryUpdate、5 条 warning、0 条 error；
- AG03 返回的 24 条重复结果提案全部拒绝，1 条结论提案经确认写入，项目版本 `5 → 6`；
- AG04 真实项目关联调用 1 次：HTTP `200`、`call_state=success`、响应状态 `partial_success`，产生 4 个 artifacts、5 条 evidence、4 条 MemoryUpdate、8 条 warning、0 条 error；
- AG04 的论文提纲、实验结果正文和结果讨论 3 条材料经逐项审阅确认写入，项目版本 `6 → 7`；
- AG04 的 `citation_audit` 仍为 1 条 `pending_user`，因此学术材料尚未完全冻结。

## 当前项目状态

- 项目版本：`7`；
- 已确认正式对象：研究问题、证据、Claims、候选创新、假设、实验方案、评价指标、24 条结果、1 条结论和 3 条学术材料；
- 待确认更新：1 条 AG04 引用核查材料；
- 所有演示结果均保持脱敏或 `demo_only` 标记；正式项目知识仍遵循“暂存—确认—写入”。

## P7 / RELEASE 门槛

已满足：

- T01—T10 自动化回归；
- AG01—AG04 独立 API Gate 和项目关联真实调用；
- 三条网页 Demo 的主要链路与确认写入；
- 页面 AI 辅助提示和后端凭证隔离。

尚未满足：

- 至少两名真实目标用户的试用与结构化反馈记录；
- 云服务器、域名/HTTPS 和反向代理的实际部署证据；
- 引用核查材料的最终确认或拒绝；
- RELEASE 标签及最终提交材料包。

## 安全与审计

未在证据中记录凭证、Authorization、Flow ID、完整端点、完整请求、完整响应或供应商 envelope；未执行 Git commit；未执行自动重试。
