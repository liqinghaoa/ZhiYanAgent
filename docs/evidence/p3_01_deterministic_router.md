# P3-1：AG00 确定性 Router 策略与受控阻断

## 输入与输出边界

`RoutingInput` 只接收未来意图识别器和上下文读取步骤已取得的结构化任务类型与有限上下文。`DeterministicRouter` 仅返回 `RouterDecision`，不构造正式 `AgentRequest`，因此本轮 `request_json` 固定为 `null`。模块不导入配置、Repository 或网络客户端。

## 路由表

| task_type | 条件 | route_target | decision_status |
|---|---|---|---|
| `research_insight` | 项目 ID、研究主题、研究背景或可解析文档、任务列表齐全 | `AG01_ResearchInsight` | `ready` |
| `research_insight` | 任一必填条件缺失 | `NEED_USER_INPUT` | `need_user_input` |
| `experiment_design` | 始终 | `AGENT_UNAVAILABLE` | `blocked` / `E300_AGENT_UNAVAILABLE` |
| `result_validation` | 始终 | `AGENT_UNAVAILABLE` | `blocked` / `E300_AGENT_UNAVAILABLE` |
| `academic_output` | 始终 | `AGENT_UNAVAILABLE` | `blocked` / `E300_AGENT_UNAVAILABLE` |
| `project_review` | 有项目 ID | `PROJECT_MEMORY_REVIEW` | `ready` |
| `project_review` | 无项目 ID | `NEED_USER_INPUT` | `need_user_input` |
| `unknown` | 始终 | `NEED_USER_INPUT` | `need_user_input` / `E103_UNSUPPORTED_TASK_TYPE` |

研究洞察的精确缺失字段为：`project_id`、`payload.research_topic`、`payload.research_background_or_document`、`payload.requested_tasks`。项目阶段仅在输入存在且已验证时原样透传；Router 不猜测阶段。

## 受控阻断与未实现项

AG02—AG04 尚未通过自建系统的真实 API Gate，因此一律产生 `E300_AGENT_UNAVAILABLE`，不伪造调用或 Mock 成功。

未实现：星火意图识别、数据库读取、ProjectMemory 调用、AG01 调用、任何 AgentRequest 构造、FastAPI 路由和页面。

## 验证

本轮测试只执行离线 Pydantic 与纯策略逻辑，未读取 `.env`、未访问网络、未调用模型或数据库。

- `python -m pytest tests/unit/test_router.py -q`：12 passed
- `python -m pytest -q`：71 passed，1 个既有第三方弃用警告
- `git diff --check`：通过
