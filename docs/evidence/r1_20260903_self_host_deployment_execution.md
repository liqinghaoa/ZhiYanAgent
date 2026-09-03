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

## 边界与后续

- 当前仅配置了 `.env.example` 的空凭证模板；未执行真实 Agent 调用。填入真实 Flow ID/API 凭证后需重启容器并按真实调用规则单次验收。
- 当前为 HTTP + IP 访问，尚未配置域名和 HTTPS。获得域名后再启用 `nginx/zhiyan-agent.conf` 的 TLS 配置并运行 Certbot。
- 应用登录鉴权暂未实现；当前仅按用户要求完成部署，不代表适合长期公开运营。
- 未通过阿里云 API 修改安全组；公网访问依赖安全组已开放 TCP 80。TCP 8000 未对外开放。
- 未读取、输出或备份 `.env` 内容；未提交 Git；未执行真实外部 Agent 请求。
