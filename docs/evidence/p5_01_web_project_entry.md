# P5-1：网页项目入口、创建/恢复与研究信息编辑

## 范围

新增单页中文项目入口和最小 JSON API。页面可新建或恢复项目、展示项目元信息、保存研究主题/背景/目标/约束，并显示真实项目回顾。AG01 按钮保持禁用并标注 P5-2 接入。

## API 映射

- `POST /api/projects/resolve`：复用 P3-2 的显式项目、会话恢复、新建空项目优先级；
- `GET /api/projects/{project_id}`：读取 `ResearchProjectContext`；
- `PATCH /api/projects/{project_id}/profile`：复用 P3-3 的严格版本与 no-op 行为；
- `GET /api/projects/{project_id}/review`：复用 P2-5 的只读回顾。

写入由 API 路由统一提交，项目不存在映射为 `E200_PROJECT_NOT_FOUND`，版本冲突映射为 `E201_PROJECT_VERSION_CONFLICT`。路由不自行编写 SQL。

## 自动化验证

- `python -m pytest -q`：127 passed，1 个既有第三方弃用警告；
- `git diff --check`：通过；
- API 测试使用 Alembic 迁移后的临时 SQLite，不读取本机数据库内容，也不调用 Agent 或网络。

## 本地页面验证

在迁移后的本地服务上验证首页可访问、项目会话表单与项目回顾区存在，且 AG01 按钮为禁用状态。使用非敏感本地测试项目完成新建、研究信息保存和回顾读取：项目版本从 1 变为 2，正式对象数与待确认更新数均为 0。随后已停止 Uvicorn。

本轮未调用 AG01、未写 Trace、未暂存 MemoryUpdate、未写正式对象，也未访问外网或记录密钥。
