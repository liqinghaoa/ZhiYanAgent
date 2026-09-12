# AG01 API Gate 脱敏验证记录

## 范围与安全边界

仅验证讯飞星辰托管的 `AG01_ResearchInsight` 工作流 API。未调用或实现 AG02、AG03、AG04，也未实现 AG00 业务路由、ProjectMemory、页面、数据库或 FastAPI。

- 调用方式复用官方 Python Demo 的 HTTPS `POST`、Bearer 鉴权、`flow_id`、非流式响应机制。
- 根据真实 AG01 开始节点协议，`parameters` 同时传入 `request_json` 和 `AGENT_USER_INPUT`。
- `docs/api_inform.md` 的 AG01 块仅在当前进程中提供 API Key、API Secret 和配套的 `API Flowid`；没有创建或修改 `.env`。
- 没有保存原始请求或原始响应；脚本和报告不含密钥、Authorization、FlowId、完整端点或敏感 URL 参数。

## 实际业务输入摘要

`parameters.request_json` 为完整公共 `AgentRequest` JSON 字符串；`parameters.AGENT_USER_INPUT` 为同一请求的 `user_query`：

```json
{
  "schema_version": "1.0.0",
  "request_id": "REQ-P0-AG01-001",
  "trace_id": "TRC-P0-AG01-001",
  "project_id": "PRJ-DEMO-001",
  "base_project_version": 1,
  "task_type": "research_insight",
  "user_query": "请围绕腹部MRI L3层多区域骨骼肌分割，识别可验证的研究问题与候选创新方向。",
  "context_snapshot": {
    "project_stage": "research_positioning",
    "research_topic": "腹部MRI L3层多区域骨骼肌分割"
  },
  "payload": {
    "user_input": "请围绕腹部MRI L3层多区域骨骼肌分割，识别可验证的研究问题与候选创新方向。"
  },
  "caller": {
    "agent_id": "AG00_Zhiyan_Main",
    "agent_version": "0.1.0-dev"
  }
}
```

## 实际执行命令

因 Windows 下 `conda run` 转发响应时触发 GBK 编码错误，最终使用 `zhiyan_agent` 环境自身的 Python 解释器执行；运行环境未改变：

```powershell
E:\resarch\Anaconda3\envs\zhiyan_agent\python.exe scripts\ag01_api_gate.py
E:\resarch\Anaconda3\envs\zhiyan_agent\python.exe scripts\ag01_api_gate.py --negative
```

运行前仅在当前 PowerShell 进程中从本地 AG01 配置块设置所需环境变量，没有把值写入磁盘或终端。

## 真实调用结果

首次双参数调用遇到一次连接超时；相同配置重试后成功取得真实响应：

```json
{
  "event": "api_gate",
  "mode": "real",
  "call_state": "http_success",
  "http_status": 200,
  "response_parseable": true,
  "contract_valid": true,
  "failure_category": null,
  "status": "need_user_input",
  "response_id": "RSP-P0-AG01-001",
  "request_id": "REQ-P0-AG01-001",
  "trace_id": "TRC-P0-AG01-001",
  "project_id": "PRJ-DEMO-001",
  "summary_text_preview": "当前研究洞察请求缺少必要信息：payload.research_topic、payload.requested_tasks、payload.research_background_or_document。请补充后重新提交。\n\n本内容由AI辅助生成，仅供科研流程提示，需由研究人员检查输入信息后继续。",
  "memory_updates_count": 0,
  "warnings_count": 0,
  "errors_count": 3,
  "artifacts_count": 0
}
```

`need_user_input` 是公共合同允许的状态。它表明 API 与合同 Gate 已通过，但本测试输入尚不足以让 AG01 生成研究洞察成果；工作流明确要求 `payload.research_topic`、`payload.requested_tasks` 和 `payload.research_background_or_document`。

## 公共合同逐项校验

| 校验项 | 结果 |
|---|---|
| `schema_version == 1.0.0` | PASS |
| `response_id` 使用 `RSP-` 前缀 | PASS |
| `request_id` 与请求一致 | PASS |
| `trace_id` 与请求一致 | PASS |
| `project_id` 与请求一致 | PASS |
| `base_project_version == 1` | PASS |
| `agent_id == AG01_ResearchInsight` | PASS |
| `task_type == research_insight` | PASS |
| `status` 属于公共 `response_status` | PASS |
| `agent_version`、`summary_text`、`created_at` 为非空字符串 | PASS |
| `artifacts`、`evidence`、`memory_updates`、`warnings`、`errors`、`next_actions` 为数组 | PASS |
| `quality` 为对象 | PASS |
| Artifact、MemoryUpdate、Warning、Error 元素类型与枚举 | PASS |

## 受控失败结果

`--negative` 只在内存中使用明显无效的临时 FlowId，不修改 `.env`、真实 FlowId或密钥：

```json
{
  "event": "api_gate",
  "mode": "negative",
  "call_state": "http_success",
  "http_status": 200,
  "response_parseable": true,
  "workflow_business_code": 20805,
  "workflow_message_preview": "OpenAPI output error",
  "workflow_output_length": 0,
  "contract_valid": false,
  "failure_category": "workflow_business_error"
}
```

该调用被准确识别为业务失败，没有因 HTTP `200` 被误判为成功。

## Gate 结论

`PASS` — 已完成真实 AG01 调用，取得并解析真实响应，公共 `AgentResponse` 合同全部校验通过，且受控失败被准确识别。

业务边界：本次真实响应状态为 `need_user_input`，并非已经生成研究洞察成果；这不影响 API/合同 Gate 通过，但后续业务测试必须按 AG01 输入协议补齐上述三个 `payload` 字段。
