# ZhiYanAgent

轻量自建 AG00 编排服务与 ProjectMemory，提供项目创建/恢复、确认状态机、四个固定 Demo Agent 调用和脱敏结果回顾。

## 本地运行

```powershell
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000/。浏览器只访问 AG00 后端，凭证仅由后端从本机 `.env` 读取；`.env` 不应提交或复制到镜像。

## Docker Compose

复制 `.env.example` 为本机 `.env` 并填入部署配置后执行 `docker compose up --build`。服务默认监听 `127.0.0.1:8000`，启动时自动执行 Alembic 迁移，SQLite 数据持久化到宿主机 `data/`。

## 安全边界

- 不在浏览器、Trace 或页面中显示密钥、Authorization、Flow ID 或供应商原始响应。
- Agent 输出只能先进入待确认队列；用户确认后才写入正式 ProjectMemory。
- 固定 Demo 数据均为脱敏演示数据，不能当作真实实验结论。

更完整的部署说明见 [DEPLOYMENT.md](DEPLOYMENT.md)。
