# 自建服务器部署执行证据（2026-09-03）

## 目标

将当前 `ZhiYanAgent` 网页系统部署到阿里云 Ubuntu 24.04 ECS（公网 IP `47.253.217.106`），使用 Docker Compose 运行 FastAPI，使用 Nginx 反向代理。

## 已执行

- 服务器安装 Docker Engine、Docker Compose v2、Nginx、Certbot、Git 和 unzip。
- 上传经过清理的应用包；未上传 `.env`、本地 `data/`、SSH 目录、私钥或 `docs/api_inform.md`。
- 在服务器 `/opt/zhiyan-agent` 创建 `.env` 模板并设置权限 `600`，创建 `data/` 并设置权限 `700`。
- 执行 Docker 构建，容器启动时完成 Alembic 迁移。
- 配置 Nginx HTTP 反向代理，Uvicorn 仅绑定 `127.0.0.1:8000`。

## 验证结果

- 容器状态：`healthy`
- 数据库：`data/zhiyan.db` 已生成（98,304 bytes）
- Nginx：`active`
- 服务器本机 `/healthz`：HTTP 200
- 公网 `http://47.253.217.106/healthz`：HTTP 200
- 公网首页：HTTP 200
- 公网静态 JS：HTTP 200

## R2.1/R2.2 最终公网验收

- 未登录访问 `/`：HTTP 303，重定向到 `/login`。
- `/login`：HTTP 200；`/register`：HTTP 200。
- 未登录 `POST /api/projects/resolve`：HTTP 401，返回认证要求。
- 公网 `/healthz`：HTTP 200。
- 本次验收未注册账户、未创建项目、未调用 Agent、未写入业务数据。

## R2.3 工作台验收

- `/app` 未登录：HTTP 303，重定向到 `/login`。
- 已部署工作台页面、项目列表 API 和显式“新建项目”流程；项目详情通过 `/project/{project_id}` 打开并可返回工作台。
- 线上已有账户和项目数据保持不变；部署前核对为 `USERS=1`、`PROJECTS=1`、`UNOWNED_PROJECTS=0`，既有项目仍归属首个管理员账户。
- R2.3 定向测试：`21 passed, 1 warning`；全量测试：`192 passed, 1 failed`，唯一失败为工作区原先删除的 `AG04.py` 兼容测试。

## 边界与后续

- 当前仅配置了 `.env.example` 的空凭证模板；未执行真实 Agent 调用。填入真实 Flow ID/API 凭证后需重启容器并按真实调用规则单次验收。
- 当前为 HTTP + IP 访问，尚未配置域名和 HTTPS。获得域名后再启用 `nginx/zhiyan-agent.conf` 的 TLS 配置并运行 Certbot。
- 应用已实现用户名/密码登录鉴权；当前仍未配置域名和 HTTPS，不建议收集真实用户密码用于长期运营。
- 未通过阿里云 API 修改安全组；公网访问依赖安全组已开放 TCP 80。TCP 8000 未对外开放。
- 未读取、输出或备份 `.env` 内容；未提交 Git；未执行真实外部 Agent 请求。

## R2.4 项目详情页重构与部署验收

- 项目详情页增加项目名称、归属用户、版本/状态摘要，并提供返回工作台入口。
- 增加页内导航：概览与研究资料、Agent 工作流、待确认更新、项目回顾。
- 保留现有研究资料、AG01–AG04、待确认更新、项目回顾、取消/超时及证据展示能力。
- 从 `/project/{project_id}` 进入时自动加载项目并隐藏旧的“项目会话/新建恢复”区域；无权或未登录访问仍按认证策略处理。
- 本地语法检查通过（Python、`app.js`、`dashboard.js`）。R2.4 定向测试：`21 passed, 1 warning`；全量测试：`192 passed, 1 failed`，唯一失败仍为工作区原先删除的 `AG04.py` 兼容测试。
- 已上传清理部署包并在 `/opt/zhiyan-agent` 重建 Docker Compose 服务；服务器保留 `.env` 与 `data/`。
- 线上核验：容器 `healthy`；本机 `/healthz` HTTP 200；未登录 `/`、`/app`、`/project/PRJ-20260903-052914-DF1729` 均 HTTP 303 重定向到 `/login`；`/login`、`/register` HTTP 200；未登录项目 API HTTP 401。
- 本次 R2.4 验收未注册账户、未创建项目、未调用 Agent、未读取或输出 `.env` 内容。

## 任务中心工作空间改造

- 项目详情页改为任务中心布局：左侧任务列表与项目回顾、中间 Agent 任务工作区与任务时间线、右侧 ProjectMemory 与本次上下文选择。
- 新增统一“新建 Agent 任务”入口；用户可自由选择 AG01–AG04，不存在强制研究流程模式。
- Agent 结果会生成任务卡，并提供将当前结果准备转交给其他 Agent 的入口；转交前用户仍可检查任务说明与上下文。
- ProjectMemory 选择器展示项目基础资料、正式对象统计和待确认建议；选择意图记录在任务卡中，正式知识仍须通过待确认更新确认写入。
- 兼容保留现有 AG01 自定义调用、AG01–AG04 固定 Demo 调用、取消/超时、结果安全投影和待确认更新操作；未修改公共 Agent 合同，也未新增真实 Agent 调用。
- 页面契约与认证相关定向测试：`21 passed, 1 warning`；全量回归：`192 passed, 1 failed`，唯一失败仍为工作区此前删除的 `AG04.py` 兼容测试。

## R2.5 任务持久化与 ProjectMemory 选择

- 新增 `agent_tasks` 内部表及迁移 `r2_05_agent_tasks`，持久化项目任务卡：Agent、任务说明、上下文引用、来源任务、状态和安全结果摘要。
- 新增页面级 API：`GET/POST /api/projects/{project_id}/tasks`、`PATCH /tasks/{task_id}/result`；所有任务按当前登录用户和项目归属隔离。
- 新增 `GET /api/projects/{project_id}/memory-items`，返回项目基础资料与正式对象的元数据选择项，不返回 `object_json` 等敏感正文。
- 结果转交会携带来源任务 ID，创建新的草稿任务；不会自动提交或自动调用下一个 Agent。
- R2.5 定向测试：`21 passed, 1 warning`；全量回归：`193 passed, 1 failed`，唯一失败为工作区此前删除的 `AG04.py` 兼容测试。
- 已部署至 `/opt/zhiyan-agent` 并重建容器；公网 `/healthz` HTTP 200，未登录首页/工作台仍重定向 `/login`，登录/注册页 HTTP 200。
- 本轮未调用真实 Agent、未创建用户或项目、未读取或输出 `.env`，未覆盖服务器 `data/`。

## R2.6 选定上下文接入 Agent 请求

- `ResearchInsightRequest` 与页面级 `DemoAgentRequest` 增加内部 `context_refs`，不改变公共 `AgentRequest` 合同。
- ProjectMemory 仓储按当前项目所有权解析引用，仅允许已确认对象进入上下文；未知、跨项目、待确认或被拒绝对象会受控阻断，不调用专业 Agent。
- 生成的 `ProjectContextSnapshot` 仅包含选中对象的安全元数据和对应 ID 引用，不向浏览器返回 `object_json`，不把待确认建议自动作为正式上下文。
- AG02–AG04 项目关联请求使用用户选择的对象子集；未选择时保持既有兼容行为。前端任务提交和固定/自定义 Agent 请求均发送当前上下文引用。
- 定向测试：`22 passed, 1 warning`；全量回归：`193 passed, 1 failed`，唯一失败仍为工作区此前删除的 `AG04.py` 兼容测试。
- 已部署至 `/opt/zhiyan-agent` 并完成容器重建；公网 `/healthz` HTTP 200，首页/工作台未登录跳转 `/login`，登录/注册页 HTTP 200。
- 本轮未调用真实 Agent、未创建用户或项目、未读取或输出 `.env`，未覆盖服务器 `data/`。
