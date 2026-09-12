# ADR-001：Release 入口与路由映射

## 状态

Accepted for the lightweight self-hosted release candidate.

## 决策

- Release 入口是自建 FastAPI AG00 服务；旧星辰 AG00 仅作为历史原型和调试证据保留。
- AG01—AG04 继续由自建适配器通过 HTTPS 调用已发布的星辰工作流。
- ProjectMemory、确认状态机、版本审计和脱敏 Trace 由 AG00 负责；专业 Agent 不直接写入正式项目记忆。
- 当前实现采用项目化 HTTP 路由（`/api/projects/{project_id}/...`）。实现指南中的 `/api/chat`、`/api/pending/*` 和 `/api/projects/{id}/traces` 是概念接口，本版本通过项目化路由提供等价能力，不新增会改变公共合同的别名接口。

## 约束与后果

公共 `AgentRequest`、`AgentResponse`、`MemoryUpdate`、枚举、ID 前缀和错误码语义保持不变。正式部署必须由 Nginx 终止 TLS，并将请求反代到仅监听回环地址的 Uvicorn；云端域名、证书和凭证属于部署阶段外部资源，当前仓库不声称已配置。

## 证据

本决策与 `app/main.py`、`app/api/routes/projects.py`、`docker-compose.yml` 和 `DEPLOYMENT.md` 的实际实现保持一致。云端部署和真实用户试用将在 R2/R4 分别验收。
