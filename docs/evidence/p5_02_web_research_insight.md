# P5-2：网页研究洞察调用、结果展示与待确认项显示

## 范围与调用边界

首页在项目已加载、研究主题和研究背景均已保存后，才允许用户显式点击“运行研究洞察（AG01）”。该动作按固定 `research_insight` 路径依次复用确定性 Router、P4-1 请求构造、P4-2 适配器边界与 P4-4 执行服务。

Router 或请求构造返回 `need_user_input`、`blocked` 时，页面仅展示公共错误与缺失字段，不创建请求、不调用客户端、不写 Trace。进入执行后，路由层统一提交或回滚；P4-4 继续负责脱敏 Trace 和合法 `MemoryUpdate` 的 `pending` 暂存。

## 页面与安全展示

- 页面显示调用状态、摘要、产物/证据/建议数量、公共 warnings/errors 与固定 AI 辅助生成提示；`partial_success` 明确显示为“部分完成”。
- `GET /api/projects/{project_id}/pending-updates` 仅显示更新 ID、目标集合、原因、来源 Agent、创建时间和确认状态，不返回 `new_value` 或完整暂存 JSON。
- 页面与 API 不返回请求 JSON、响应 JSON、完整 Trace、供应商 envelope、鉴权字段或配置值。

## 离线测试

`tests/unit/test_web_research_insight_api.py` 使用注入式离线客户端和 Alembic 迁移后的临时 SQLite，覆盖：缺字段和 Router 阻断不调用客户端且无 Trace、`partial_success` 的 Trace/暂存路径、空建议路径、失败路径、安全 pending 展示字段及页面区域。

验证结果：

- `python -m pytest -q`：133 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过（仅有 Git 的 CRLF 工作树提示）；
- 本轮自动化测试未读取或输出真实凭证，未访问真实网络，未调用真实 AG01。

## 未实现项

未新增 AG02—AG04、确认/拒绝页面、文件上传、登录系统或前端框架；不将离线 Mock 表述为真实 AG01 集成成功。

## 本地页面验证

使用本地 Uvicorn 打开首页，确认页面包含研究洞察问题输入、结果区与待确认区；新项目初始未填写主题/背景时，AG01 按钮为禁用状态。未点击该按钮，未发起真实网络调用；验证后已停止 Uvicorn。
