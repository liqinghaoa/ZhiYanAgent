# 部署说明

本文件描述 `zhiyan-agent` 的可复现部署基线。它不包含真实域名、服务器地址、密钥或 API 凭证，也不代表已经完成云端部署。

## 前置条件

- Docker Engine 24+ 与 Docker Compose v2；
- Nginx 与 Certbot（仅在启用 HTTPS 的服务器上）；
- 仅保存在部署主机的 `.env`，内容来自 `.env.example`，生产环境设置 `APP_ENV=release`；
- 可写的 `data/` 目录。该目录包含 SQLite 数据库和上传文件，不应提交到 Git。

## 启动

```powershell
Copy-Item .env.example .env
# 仅在部署主机编辑 .env，填入必要配置；不要将其复制到仓库、镜像或网页目录
docker compose config --quiet
docker compose up --build -d
Invoke-RestMethod http://127.0.0.1:8000/healthz
```

容器启动时先运行 `alembic upgrade head`，成功后再启动 Uvicorn；迁移失败会阻止应用启动。默认端口仅绑定本机回环地址。

## 服务器初始化

1. 将代码放到服务器上的受限目录，并确认运行用户拥有 `data/` 的读写权限。
2. 复制 `.env.example` 为 `.env`，只在服务器本地填写凭证和 Flow ID；设置 `APP_ENV=release`。
3. 执行 `docker compose config --quiet`，再执行 `docker compose up --build -d`。
4. 用 `curl http://127.0.0.1:8000/healthz` 验证容器内部服务，再配置 Nginx。

## 域名与 HTTPS

将域名的 A/AAAA 记录指向服务器，并在 DNS 生效后使用 Certbot 获取证书。复制 [`nginx/zhiyan-agent.conf`](nginx/zhiyan-agent.conf) 到 Nginx 配置目录，将 `demo.example.com` 和证书路径替换为实际值，启用站点后执行 `nginx -t && systemctl reload nginx`。HTTP 仅用于重定向到 HTTPS；证书续期由 Certbot 定时任务负责，续期后应 reload Nginx。

模板将客户端请求体限制为 10 MiB，并为同步流式 Agent 请求设置 900 秒读取/发送超时。若工作流平台的最大执行时长更短，仍以平台限制为准，不能通过代理配置突破该限制。

## 访问与反向代理

应用入口为 `/`，健康检查为 `/healthz`。Nginx 终止 TLS 后反代到仅监听回环地址的 Uvicorn。当前实现使用项目化路由（例如 `/api/projects/{project_id}/...`），与指南中的通用 `/api/chat`、`/api/pending/*`、`/api/projects/{id}/traces` 概念等价；公共协议字段不变，正式材料应以实际路由为准。

## 更新与回滚

```powershell
git pull --ff-only
docker compose build
docker compose up -d
Invoke-RestMethod http://127.0.0.1:8000/healthz
```

更新前停止写入并备份数据库；若新镜像健康检查失败，保留旧镜像并恢复代码版本后执行 `docker compose up -d`。不要用 `git reset --hard` 覆盖工作区数据。

## 备份

在低流量或停止写入时复制 `data/zhiyan.db` 到服务器受限备份目录，并保留最近版本的校验和。上传文件若纳入业务备份，应与数据库一并备份。备份中不得包含 `.env`；定期执行一次恢复演练。

## 故障排查

- 健康检查失败：查看 `docker compose ps` 与 `docker compose logs --tail=200 zhiyan-agent`，优先检查迁移和 `DATABASE_URL`。
- 页面可访问但 Agent 失败：检查服务器到星辰网关的出站连通性、凭证配置状态和应用 Trace 摘要；不要打印请求/响应正文。
- 长请求中断：检查 Nginx `proxy_read_timeout`、Uvicorn 进程和上游平台执行时限；不要盲目增加客户端连接超时。
- 数据库锁定或磁盘不足：停止写入，备份后检查 `data/` 权限和磁盘空间，再恢复服务。

## 数据与发布检查

停止写入后备份 `data/zhiyan.db`。不要备份 `.env` 到代码仓库、网页静态目录或公开对象存储。发布前先运行全量离线回归，再进行真实 Agent 调用，并保存脱敏 Trace。

本文件描述的是可部署基线，不代表云服务器、域名、证书或真实用户试用已经完成。
