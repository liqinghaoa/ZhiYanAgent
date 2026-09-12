# P4-3：受控真实 AG01 集成验证

## 范围与安全边界

复用 P4-1 的 `prepare_ag01_request(...)` 构造请求、P4-2 的 `XingchenAg01Client` 发送，通过本机已被 Git 忽略的 `.env` 加载运行配置，执行**一次**真实 AG01 调用。本轮不接入 FastAPI、不写 ProjectMemory、不写 `pending_updates`、不写 `agent_traces`、不连接数据库、不写项目版本。

- 真实调用次数：`1`。
- 使用固定、非敏感、无文件的测试输入（研究主题、背景、目标、约束均为虚构脱敏内容，`input_files=[]`）。
- 项目上下文仅在内存中构造，`PRJ-`、`REQ-`、`TRC-` 由本地 ID 生成器产生，不落库。
- 未打印、修改、复制或提交 `.env`；未输出 Key、Secret、Authorization、Flow ID、完整端点、原始请求、原始响应或完整 `response_json`。

## 必需配置加载（仅布尔值）

- AG01 必需配置已加载：`true`。

## 脱敏终端摘要

```json
{
  "event": "p4_real_ag01_integration",
  "mode": "real",
  "call_state": "success",
  "transport_and_contract_pass": true,
  "workflow_output_pass": true,
  "contract_valid": true,
  "response_status": "partial_success",
  "failure_code": null,
  "response_id_prefix_valid": true,
  "request_trace_project_correlated": true,
  "artifacts_count": 1,
  "memory_updates_count": 0,
  "warnings_count": 2,
  "errors_count": 0
}
```

## 判定结果

- 传输与合同校验：`transport_and_contract_pass=true`。新适配器成功获得并通过 `AgentResponse.model_validate_json()` 严格校验，`schema_version`、`request_id`、`trace_id`、`project_id`、`base_project_version`、`agent_id`、`task_type` 全部关联一致。
- 工作流输出：`workflow_output_pass=true`。AG01 返回 `status="partial_success"`，符合本轮受控复验的工作流输出成功判定。

## 未变更项

本轮未写入数据库、未写入 Trace、未写入 ProjectMemory、未写入 `pending_updates`、未变更项目版本、未创建或修改任何正式对象。默认 pytest 不触发网络；真实调用必须显式传入 `--real`。

## 验证命令与结果

- `python -m pytest -q`：107 passed，1 个既有第三方弃用警告。
- `git diff --check`：通过。
- `python scripts/ag01_real_integration.py`（无 `--real`）：安全退出，`call_state=not_called`，无网络调用。
- `python scripts/ag01_real_integration.py --real`：执行一次真实调用，退出码 `0`。
