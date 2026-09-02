# P3-4：Spark Ultra-32K 独立 Router 客户端

## 实现范围

新增 `app/services/spark_router.py`，实现一个可注入的 Spark Router 客户端。客户端使用文档确认的 OpenAI 兼容 HTTP 结构，默认模型为 `4.0Ultra`，采用非流式 JSON 请求并要求 `response_format.type=json_object`。

## 安全边界

- Spark 只接收脱敏的 `RoutingInput` 和允许的路由目标列表。
- 模型输出必须通过 `RouterDecision` 严格校验。
- 本地 `DeterministicRouter` 先执行必填字段和范围判断；模型不能改变本地阻断结论、任务类型或路由目标。
- 超时、传输错误、HTTP 非 2xx、顶层业务码非零、响应结构异常或模型 JSON 非法时，回退到确定性 Router。
- 客户端不读取 `.env`，不写 ProjectMemory，不创建正式对象，不持久化原始请求或响应。

## 接入方式

`create_app` 新增可选 `router` 注入参数，但默认仍使用 `DeterministicRouter`。调用方可使用 `create_spark_router(settings)` 构造客户端后显式注入，便于离线测试和灰度启用。

## 离线验证

`tests/unit/test_spark_router.py` 使用 `httpx.MockTransport` 覆盖：合法 OpenAI 兼容响应、超时回退、非法 JSON/非 2xx 回退，以及本地必填字段策略优先。

全量测试结果：`179 passed, 1 warning`。本轮未执行真实 Spark 调用。
