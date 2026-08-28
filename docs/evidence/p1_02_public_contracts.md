# P1-2 公共接口合同验证记录

## 范围

按公共接口合同 v1.0.0 实现了离线 Pydantic v2 传输模型：

- 统一对象：`AgentRequest`、`AgentResponse`；
- 共享对象：`FileRef`、`EvidenceItem`、`ClaimItem`、`Artifact`、`MemoryUpdate`、
  `ErrorItem`、`WarningItem`、`NextAction`、`ResponseQuality`、`AgentCaller`、
  `RequestedOutput`；
- 公共枚举：任务、阶段、响应、对象状态、内容性质、证据关系、证据等级、确认状态、
  隐私等级、写入操作、公共错误码和产物类型。

模型禁止未知字段，Agent 请求和响应仅接受 `schema_version: "1.0.0"`，并对已规定
前缀的 ID、`base_project_version >= 1`、枚举和值域执行离线校验。

## 测试结果

```powershell
python -m pytest tests/contract -q
# 8 passed in 0.11s

python -m pytest -q
# 19 passed, 1 warning in 0.39s
```

全量测试中的一个警告来自既有 FastAPI TestClient 的依赖弃用提示；合同测试本身无警告。
固定 JSON fixture 均为脱敏构造数据。

## 合同边界与已记录歧义

- 第 34.2 节定义了 `NeedUserInput` 对象，但第 14 节 `AgentResponse` 的顶层字段没有
  对应承载字段。为避免私自扩展公共合同，本轮仅验证既有的
  `status="need_user_input"` 与 `E101_MISSING_REQUIRED_FIELD` 组合，未新增字段。
- 除 `FileRef`、`AgentRequest` 和 `AgentResponse` 外，文档对共享嵌套对象没有逐项列出
  必填字段。本轮只实现示例已给出的字段和类型，不增加未记录字段；更细的必填性如需
  冻结，应由公共合同维护方补充。
- `payload` 的目标 Agent 专用 Schema 尚未在公共合同中分别定义，因此保持为规范对象，
  未在本轮创造 AG01--AG04 私有字段。

## 明确未接入项

尚未将这些 Pydantic 模型接入真实 AG01 Gate 脚本、数据库、ProjectMemory 或 API 路由。
新增的合同测试不导入配置模块、不读取 `.env`、不调用网络或 AG01；本轮没有记录真实
API 响应、密钥或其他敏感配置。
