# P4-1：AG01 AgentRequest 构造与预调用校验

## 范围

本轮仅从已解析的入口、项目上下文、上下文快照和 Router 决定构造并校验公共 `AgentRequest`。服务生成 `REQ-`、`TRC-`、带时区时间和可回读的 `request_json`，但不调用 AG01 或任何网络服务。

## 映射

- 项目 ID 与 `base_project_version` 取自已持久化的 `ResearchProjectContext`；
- `context_snapshot` 取 `ProjectContextSnapshot` 的 JSON 语义；
- `user_query`、会话 ID、语言和可传递 FileRef 取自 `Ag00UserInput`；
- AG01 payload 固定使用三个知识库、四类研究洞察任务、空的历史 ideas/questions，以及已持久化主题、背景和约束；
- `requested_output` 固定为 `structured_json`、`summary_text` 和 `citation_required=true`。

## 阻断

Router 不是 `research_insight / AG01_ResearchInsight / ready` 时不构造请求。缺少主题或缺少背景且没有允许文件时返回 `E101_MISSING_REQUIRED_FIELD`。任何 `sensitive_rejected` 文件返回 `blocked / E500_SENSITIVE_DATA_REJECTED`，且不传递任何文件或生成请求。

## 未实现

未调用 AG01、星火、网络或 `.env`；未写入 Trace、ProjectMemory、待确认更新、项目版本或数据库。

## 验证

测试使用固定脱敏 DTO，不读取真实数据库、`.env` 或凭证。

- `python -m pytest tests/unit -q`：82 passed
- `python -m pytest tests/contract -q`：8 passed
- `python -m pytest -q`：97 passed，1 个既有第三方弃用警告
- `git diff --check`：通过
