# P6-1：AG02 实验设计 Agent 真实 API Gate

## 范围

新增 `scripts/ag02_api_gate.py`，仅在显式 `--real` 参数下发起一次 AG02 正向工作流调用。它构造完全虚构、无文件、无数据库写入的 `experiment_design` 公共请求，并使用 AG01 Gate 已验证的工作流请求形状。

## 输入与合同检查

输入 payload 严格遵循公共合同 §29.1：使用一个明确标注为用户已确认的脱敏演示研究问题、虚构数据条件和固定输出集合。响应必须通过公共 `AgentResponse` Pydantic 校验，并精确关联请求、Trace、项目、版本、AG02 Agent ID 与任务类型。

## 脱敏输出

终端仅输出调用状态、合同/工作流 Gate 布尔值、响应状态、失败类别和各对象数量。脚本与本文档均不记录凭证、端点、Flow ID、完整 ID、请求/响应 JSON、摘要文本或供应商 envelope。

## 验证结果

- 全量离线回归：`python -m pytest -q`，137 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过；
- 真实正向调用次数：1；未重试，未运行真实负向调用；
- 脱敏 Gate 摘要：`call_state=success`、`contract_valid=true`、`transport_and_contract_pass=true`、`response_status=need_user_input`、`workflow_output_pass=false`、`failure_category=input_conditions_incomplete`、artifact 数 0、MemoryUpdate 数 0、warning 数 0、error 数 6。

传输与公共 `AgentResponse` 合同 Gate 已通过；但工作流要求补充输入条件，不能称为 AG02 业务输出通过。因此本轮不解除 AG02 的 `blocked / E300_AGENT_UNAVAILABLE`。

## 受控边界

本轮不修改 Router、网页、公共 Schema、数据库、迁移或 AG01 代码。Gate 未达到业务输出通过前，AG02 继续保持 `blocked / E300_AGENT_UNAVAILABLE`。
