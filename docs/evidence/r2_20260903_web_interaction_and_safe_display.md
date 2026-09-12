# R2 网页交互与安全展示证据（2026-09-03）

## 1. 阶段目标与实际完成情况

本轮只改进本地 FastAPI/Jinja/原生 JavaScript 网页入口，未修改公共 Agent Schema、枚举、ID 前缀、数据库迁移、默认路由或外部工作流。

已完成：

- AG01 与固定 Demo 结果展示调用状态、响应状态、HTTP 状态、一致性校验、粗粒度耗时和服务端 Trace 是否持久化。
- 自定义 AG01 展示后端安全投影的 artifacts/evidence，不暴露原始请求、完整响应、Trace ID 或凭证。
- 项目回顾展示正式对象分布和确认状态分布。
- 所有 Agent 调用使用单一活动请求锁，防止重复提交；增加 AbortController 手动取消和 12 分钟页面等待上限。
- 区分取消、页面超时、网络错误、非法 JSON、HTTP/业务错误，并给出用户可理解的安全提示。
- AG04 增加引用核验受控状态：缺少审计产物或状态未知时明确显示“不得视为已核验”，只有显式已验证状态才显示受限的已核验提示，仍要求人工复核。

## 2. 修改文件

- `app/api/routes/projects.py`
- `app/templates/index.html`
- `app/static/js/app.js`
- `app/static/css/app.css`
- `tests/unit/test_web_research_insight_api.py`
- `tests/unit/test_web_project_api.py`

## 3. 可复现验证

项目解释器：`E:\resarch\Anaconda3\envs\zhiyan_agent\python.exe`

定向网页/API测试：

```powershell
& $zhiyanPython -m pytest -q tests/unit/test_web_research_insight_api.py tests/unit/test_web_project_api.py tests/unit/test_web_pending_update_decisions_api.py
```

结果：`22 passed, 1 warning`。

全量离线回归：

```powershell
& $zhiyanPython -m pytest -q
```

结果：`189 passed, 1 warning`，约 16 秒。

## 4. 调用边界与 Trace 证据

- 本轮真实外部 Agent 调用：`0`。
- 使用的 Agent 客户端均为测试注入的 Mock/fixture；测试仅使用临时 SQLite。
- 成功响应返回 `elapsed_ms` 与 `trace_persisted=true`；未调用/阻断分支返回 `elapsed_ms=null` 与 `trace_persisted=false`。
- 未读取、打印或写入 `.env`；未访问真实网络；未重试外部请求；未部署云端；未提交 Git。
- 页面取消只中止浏览器等待，不能撤销已经在服务端开始的工作流，因此界面要求取消后刷新项目回顾和待确认更新。

## 5. 网页可见结果与未完成项

本地页面现可看到调用生命周期摘要、安全产物/证据卡片、项目统计、加载锁、取消入口和 AG04 引用审计状态。正式项目知识仍只能通过待确认更新操作写入。

未完成：真实外部 Agent/真实引用核验、云端部署、域名/DNS/HTTPS、双用户试用和发布标签；这些需要服务器、凭证、真实用户或明确授权，未在本轮越界执行。

## 6. 风险与下一阶段建议

主要剩余风险是客户端取消不等于服务端取消，以及 AG04 引用真实性仍需人工逐项确认。下一阶段应在获得明确真实调用授权、固定模板和服务端资源后，按提示词的单次调用规则进行 R3 受控验收，并保留脱敏调用证据。
