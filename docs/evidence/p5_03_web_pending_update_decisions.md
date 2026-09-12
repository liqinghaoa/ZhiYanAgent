# P5-3：网页待确认更新的确认、拒绝与项目回顾刷新

## 范围

页面新增单条待确认更新的“确认写入”和“拒绝”操作。两个 API 只复用 P2-4 `ProjectMemoryRepository` 的既有事务；路由层负责 `commit()` 或 `rollback()`，Repository 保持只 `flush()`。

## 确认与拒绝行为

- 确认路径仅处理当前项目的 `pending` 项。成功后返回处理状态、新项目版本、最新 VersionRecord 的安全摘要和 P2-5 项目回顾；正式对象和 VersionRecord 均由既有 P2-4 事务写入。
- 拒绝路径仅更新待确认项的处理审计状态；不写正式对象、不生成 VersionRecord、不递增项目版本。
- 项目或更新不存在、版本冲突、重复对象、目标不匹配、不支持的操作/集合以及二次处理，都映射为公共、安全错误，不返回完整 MemoryUpdate 或内部异常。

## 页面刷新与脱敏

待确认项仅展示更新 ID、目标集合、原因、来源 Agent、创建时间和确认状态。每一项处理时单独禁用其按钮；成功后页面重新读取项目、项目回顾和 pending 列表，展示确认后的版本变化或拒绝后的“未写入正式项目知识”说明。

页面不显示 `new_value`、请求/响应 JSON、Trace、供应商响应、端点或任何凭证。

## 验证

`tests/unit/test_web_pending_update_decisions_api.py` 使用 Alembic 迁移后的临时 SQLite 和脱敏固定数据，覆盖确认、拒绝和所有受控失败分支。

验证结果：

- `python -m pytest -q`：137 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过（仅有 Git 的 CRLF 工作树提示）；
- `python -m alembic upgrade head`：通过。

## 本地页面验证

通过本地 Uvicorn 打开首页，确认待确认更新区、确认写入控件和拒绝控件均存在；页面 HTML 不含 `new_value`、`request_json` 或 `response_json`。本次手工检查未点击任何写入或 AG01 控件，验证后已停止 Uvicorn。

本轮测试与手工页面检查均不调用 AG01、外部网络或真实 API；不将离线 fixture 表述为真实 AG01 输出。
