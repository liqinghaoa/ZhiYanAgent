# R0 比赛重构基线

记录时间：2026-09-05（Asia/Shanghai）

## 工程回归

- 命令：`python -m pytest -q`
- 结果：`220 passed, 1 warning in 51.03s`
- 警告：FastAPI `TestClient` 使用的 Starlette/httpx 兼容接口已弃用，不影响本轮功能结果。
- 原唯一失败测试加载已在部署整理提交 `674cdca` 中删除的根目录 `AG04.py`。当前测试已改为验证实际保留的 `docs/Agent/AG04_AcademicOutput.yml` 合同。

## 六项离线语义探针

- 入口：`python scripts/audit_specialist_contract_gaps.py`
- 固定输出：`docs/evidence/specialist_contract_gaps_baseline_20260905.json`
- 外部模型或 Agent 调用次数：0
- 当前仍存在的缺口：AG02 空数据条件、AG03 直接调用缺字段、AG03 描述模式合同不一致、AG04 指令伪装为已确认结论、已选对象正文缺失、长事务写锁。

## 星辰平台导出配置 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `AG01_ResearchInsight_DEV.yml` | `BD62028ED38227EF2F02283CDCE757F07D07B2BC5F3E76CDCA9CDB47B495F157` |
| `AG02_ExperimentDesign_DEV_v0.1.yml` | `85BE0C7C13229A7AD8162ADE3F8B3A7145C9CF1FBC0F31A22C6E62B15DA468FB` |
| `AG03_ResultValidation_DEV_v0.1.yml` | `2B8EE54C8F4A4D1E7F5208A2F1025664CBDF82AE6216A8A576F0E0AA09F65DB4` |
| `AG04_AcademicOutput.yml` | `1413A39611CF15433DFB8748ACAF781721120236B5CC867A94CE934C38C8DD63` |

## 匿名部署检查

- `GET http://47.253.217.106/healthz`：HTTP 200，`status=ok`，`environment=release`，版本仍显示 `0.1.0-dev`。
- `GET http://47.253.217.106/`：HTTP 303，跳转到 `/login`。
- 该检查只证明服务和登录入口可达，不证明登录后工作流或真实 Agent 调用成功。

## 工作区保护

R0 开始前已有以下未提交修改，后续实施必须按已有语义合并：

- `app/services/demo_agents.py`
- `tests/unit/test_chat_conversation_model.py`

R0 新增或修改的文件与上述两处不重叠。
