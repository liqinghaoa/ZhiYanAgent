# P4-2：Xingchen AG01 HTTP 适配器与离线响应合同测试

## 依赖注入与请求映射

XingchenAg01Client 仅接收上层显式注入的运行配置和 httpx Client。模块不导入 Settings，也不加载 .env。请求按已验证 Gate 形状构造：非流式 POST，含 flow_id、会话 uid、parameters.request_json、parameters.AGENT_USER_INPUT、固定 ext 和 stream=false；不会自动重试。

## 响应提取与完整性

适配器按 Gate 的递归策略从外层对象、数组或嵌套 JSON 文本中查找公共 AgentResponse，再用 AgentResponse.model_validate_json() 校验。成功后额外比对 schema、请求 ID、Trace ID、项目 ID、项目版本、AG01 身份和任务类型。返回的 response_json 由已校验对象重新序列化，不保留外层原始响应。

## 安全失败映射

- 缺少运行配置：blocked / E300_AGENT_UNAVAILABLE；
- 超时：failed / E301_WORKFLOW_TIMEOUT；
- 传输、非 2xx HTTP 或工作流业务错误：failed / E302_SUBFLOW_FAILED；
- 外层/内层 JSON、输出路径、Schema 或关联字段问题：failed / E102_SCHEMA_VALIDATION_FAILED。

错误对象不含端点、鉴权、密钥、Flow ID 或原始响应。本轮不写 Trace 或 ProjectMemory。

## 离线合同测试

所有 fixture 均标记为 mock 且是虚构脱敏数据。测试只使用 httpx.MockTransport；通过仅证明离线合同测试通过，不代表真实 AG01 集成成功。

- python -m pytest tests/contract -q：18 passed
- python -m pytest tests/unit -q：82 passed，1 个既有第三方弃用警告
- python -m pytest -q：107 passed，1 个既有第三方弃用警告
- git diff --check：通过
