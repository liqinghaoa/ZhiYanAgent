# P6.1：项目对象驱动的 Agent 串联（离线验收）

## 当前阶段

P6.1 项目对象链路：AG01 已确认对象驱动 AG02；AG03 已补齐并确认脱敏 `demo_only` 结果对象，具备一次项目关联真实调用的前置条件。

## 已实现功能

- 固定 Demo 路由读取当前项目正式对象，仅接受 `user_confirmed`、`expert_confirmed`、`validated` 或 `partially_supported` 状态。
- AG01 的待确认更新仍必须经过用户确认后才成为正式对象；未确认内容不会传给下游 Agent。
- AG02 关联请求使用已确认研究问题或候选创新的实际项目对象 ID，并标记为 `project_linked`。
- AG03 要求已确认假设、实验方案、评价指标和结构化结果；AG04 要求已确认研究问题、候选创新、实验方案和结论。
- 缺少前置对象时不调用专业 Agent，返回受控 `blocked / E203_OBJECT_STATUS_NOT_ALLOWED` 及缺少集合名称。
- 所有 Agent 返回的 MemoryUpdate 仍只进入待确认队列，不自动写入正式项目知识。

## 离线测试结果

- 定向测试：27 passed。
- 全量测试：181 passed，1 warning。
- 新增路由验收证明：确认 AG01 候选创新后 AG02 才执行一次关联调用；AG03/AG04 前置对象不足时下游调用次数均为 0。

## 真实 API / 数据库 / 页面证据

本轮执行 1 次 AG02 项目关联真实调用并生成 1 条真实 Trace。脱敏结果为 `call_state=success`、`response_status=partial_success`、5 个 artifacts、5 条 MemoryUpdate、1 条 warning、0 条 error。5 条 AG02 更新经批量用户确认后写入正式对象，项目版本从 2 增至 3；正式对象包括 1 个假设、1 个实验方案和 3 个评价指标。测试与确认均通过既有“暂存—用户确认—写入”事务完成。

随后执行 1 次 AG03 项目关联真实调用，生成 1 条真实 Trace。脱敏结果为 HTTP `200`、`call_state=success`、公共合同已解析，但 `response_status=failed`，错误为 `E102_SCHEMA_VALIDATION_FAILED`（字段 `payload.structured_results`）；工作流提示结果记录必须包含 `experiment_id`、`metric_id` 和 `value`。本次未生成 artifacts 或 MemoryUpdate，未发生自动重试，项目版本保持为 4。该结果不判定为 AG03 业务成功。

针对上述输入形状问题，项目关联构造层已增加受限的 `demo_only` 结果投影：仅当演示结果已有 `group_a_mean` 时，补充实验方案中的正式比较实验 ID、评价指标 ID，并将 `group_a_mean` 明确映射为 `value`，同时保留原始比较字段和 `value_source`。非 `demo_only` 结果不自动补字段。离线全量测试现为 `182 passed, 1 warning`。

修正后再执行 1 次 AG03 项目关联真实调用。脱敏结果为 HTTP `200`，请求连接完成但最终公共响应未通过 `AgentResponse` 校验，安全分类为 `agent_response_invalid`，错误码 `E102_SCHEMA_VALIDATION_FAILED`。本次未生成 artifacts、MemoryUpdate 或待确认更新，项目版本保持为 4，未自动重试。说明结构化结果输入校验问题已越过，当前阻塞点转移到 AG03 结束节点的最终响应包装或公共字段生成。

随后将平台已验证的 24 条病例级 `demo_only` 结果（基线、完整方法、消融各 8 条）接入当前黄金模板。离线全量测试为 `183 passed, 1 warning`，三组结果均包含 `experiment_id`、`metric_id`、`value`。基于该模板执行 1 次新的 AG03 项目关联真实调用；本次在收到 HTTP 响应前发生 `transport_error`，无 HTTP 状态、无公共响应、无 artifacts/MemoryUpdate，项目版本保持为 4，未自动重试。该调用不判定为 AG03 业务成功。

网络调整后再次执行 1 次 AG03 项目关联真实调用，返回 HTTP `200`、`call_state=success`、`response_status=partial_success`，公共合同有效；产生 3 个 artifacts、5 条 evidence、25 条 MemoryUpdate、2 条 warning、0 条 error。25 条更新（24 条 ResultRecord、1 条 ConclusionRecord）先保留为 pending；因工作流未回传 `demo_only`，在确认前对 pending `new_value` 补回 `demo_only=true`（结果同时保留 `data_status=deidentified_demo_only`），随后通过同版本批量确认一次性写入。项目版本从 4 增至 5，正式结果对象 25 个、结论对象 1 个，均为 `user_confirmed` 且保留 `demo_only=true`。

## 已知限制和受控阻断功能

- 当前完成 AG01 → AG02 的项目对象关联真实切片；AG03 已具备平台验证通过的 24 条病例级黄金输入，并已验证一次最终响应修复版本。最新项目关联调用受传输层失败阻断，需排查 VPN/代理/TLS/网关连通性后再申请下一次调用。AG04 仍需等待 AG03 结论对象确认。
- 固定 Gate 夹具在空项目上仍可用于离线兼容回归，并明确标记为 `fixed_gate_fixture`，不等同于项目链路成功。

## 是否满足进入下一阶段门槛

满足 P6.1 第一切片的离线验收条件；AG03 的项目对象和网关边界已完成验证，业务输出验收待修正结果输入字段后进行。完整链路仍需 AG03 产生并确认结论对象后再进入 AG04。
