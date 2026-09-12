# P6-3：AG04 学术成果整理 Agent 真实 API Gate

## 范围

新增 `scripts/ag04_api_gate.py`。无 `--real` 时零网络退出；显式 `--real` 时最多进行一次 AG04 正向工作流调用。请求仅包含完全虚构、无数据库来源的用户确认演示对象。

## 输入与验证

请求严格遵循公共合同 §31.1，包含固定的成果类型、语言、风格、允许状态、占位引用样式与必需输出。响应必须通过公共 `AgentResponse` Pydantic 校验，并精确关联请求、Trace、项目、版本、AG04 Agent ID 与任务类型。

## 脱敏边界

脚本只输出调用状态、合同/工作流 Gate 布尔值、响应状态、失败类别与对象数量；不输出凭证、端点、Flow ID、完整 ID、请求/响应 JSON、摘要文本或供应商 envelope。

## 验证结果

- 全量离线回归：`python -m pytest -q`，137 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过；
- 真实正向调用次数：1；未重试，未执行真实负向调用；
- 脱敏 Gate 摘要：`call_state=failed`、`contract_valid=false`、`transport_and_contract_pass=false`、`response_status=null`、`workflow_output_pass=false`、`failure_category=network_error`、artifact 数 0、MemoryUpdate 数 0、warning 数 0、error 数 0。

本次调用未获得可验证的 `AgentResponse`，因此传输与公共合同 Gate、业务输出 Gate 均未通过。AG04 因此继续保持 `blocked / E300_AGENT_UNAVAILABLE`。

AG04 在业务输出 Gate 通过前继续保持 `blocked / E300_AGENT_UNAVAILABLE`。
