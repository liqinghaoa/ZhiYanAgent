# P6-2：AG03 结果分析与结论验证 Agent 真实 API Gate

## 范围

新增 `scripts/ag03_api_gate.py`。无 `--real` 时零网络退出；显式 `--real` 时最多进行一次 AG03 正向工作流调用。请求与合同输入仅使用完全虚构的脱敏演示对象，不读写数据库。

## 输入与验证

请求遵循公共合同 §30.1：包含一个用户已确认的演示假设、演示实验方案、结构化演示结果、指标定义和固定分析集合。响应必须通过公共 `AgentResponse` Pydantic 校验，并与请求的版本和关联字段一致，且 Agent ID/任务类型必须精确为 AG03/result validation。

## 脱敏边界

脚本只输出调用状态、合同/工作流 Gate 布尔值、响应状态、失败类别与对象数量；不输出凭证、端点、Flow ID、完整 ID、请求/响应 JSON、摘要文本或供应商 envelope。

## 验证结果

- 全量离线回归：`python -m pytest -q`，137 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过；
- 真实正向调用次数：1；未重试，未执行真实负向调用；
- 脱敏 Gate 摘要：`call_state=success`、`contract_valid=true`、`transport_and_contract_pass=true`、`response_status=need_user_input`、`workflow_output_pass=false`、`failure_category=input_conditions_incomplete`、artifact 数 0、MemoryUpdate 数 0、warning 数 0、error 数 3。

传输与公共 `AgentResponse` 合同 Gate 已通过，但 AG03 工作流仍要求补充输入条件，不能称为业务输出通过。AG03 因此继续保持 `blocked / E300_AGENT_UNAVAILABLE`。

AG03 在业务输出 Gate 通过前继续保持 `blocked / E300_AGENT_UNAVAILABLE`。
