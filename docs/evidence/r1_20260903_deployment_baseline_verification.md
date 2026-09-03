# R1 部署基线验证记录（2026-09-03）

## 范围

本记录只覆盖本地部署准备和可复现验证，不代表已完成云端部署、域名解析、HTTPS 配置或正式 RELEASE。

## 已完成修改

- 新增 `nginx/zhiyan-agent.conf`：占位域名、TLS 证书路径、HTTP→HTTPS 重定向、10 MiB 请求体限制，以及 900 秒上游读写超时。
- 完善 `DEPLOYMENT.md`：服务器初始化、域名与 HTTPS、更新/回滚、备份、故障排查和路由映射说明。
- 更新 `.env.example` 与 `docker-compose.yml` 的生产默认 `APP_ENV=release`；未写入任何凭证值。
- 新增 `docs/adr/ADR-001-release-entry-and-route-mapping.md`，记录自建 AG00 Release 入口及项目化路由映射决策。

## 可复现命令与结果

| 命令 | 结果 |
| --- | --- |
| `docker compose config --quiet` | 通过（退出码 0） |
| `docker info` | Docker Engine 29.7.2 已就绪 |
| `docker compose build` | 首次未完成：拉取 `python:3.11-slim` 时 Docker Hub OAuth 请求返回 EOF；本机无缓存基础镜像 |
| `docker compose up -d` | 尝试执行但失败；Compose 再次因基础镜像 Registry OAuth 连接失败而无法创建容器 |
| `GET http://127.0.0.1:8000/healthz` | 未执行容器检查；无容器启动 |
| `docker compose down` | 未执行；本轮没有启动容器 |
| `nginx -t` | 未执行；本机未发现 Nginx 可执行文件 |
| `E:\resarch\Anaconda3\envs\zhiyan_agent\python.exe -m pytest -q` | `189 passed, 1 warning` |

## 阻断与下一步

当前唯一 R1 验证阻断是 Docker Hub 基础镜像拉取失败，需要在网络可访问 Docker Registry 的环境重新执行构建、启动、健康检查和停止验证。该阻断不改变代码测试结果，也不应被描述为 Docker 部署成功。

## 网络调整后的复验

用户调整网络环境后再次执行 `docker compose build`，仍在拉取 `python:3.11-slim` 的 OAuth 阶段失败：到 `auth.docker.io:443` 的 TCP 连接超时/连接失败。随后尝试 `docker compose up -d`，结果相同，未创建容器；因此无法执行容器 `/healthz`，也没有需要停止的容器。

## Docker 本地闭环复验

后续代理配置生效后，重新执行 `docker compose build` 成功，完成 `python:3.11-slim` 拉取、依赖安装和镜像导出。随后执行 `docker compose up -d` 成功创建并启动 `zhiyan-agent`。`GET http://127.0.0.1:8000/healthz` 返回安全摘要：`status=ok`、`service=zhiyan-agent`、`version=0.1.0-dev`；Docker 健康状态为 `healthy`，端口仅绑定 `127.0.0.1:8000`。

本机 `.env` 的 `APP_ENV=dev` 覆盖了 Compose 默认值，因此该本地容器的 health 响应显示 `environment=dev`。服务器部署时必须在服务器本地 `.env` 明确配置 `APP_ENV=release`，不应将本机 `.env` 或任何凭证写入镜像、仓库或证据记录。

验证完成后执行 `docker compose down`，容器及临时网络均已停止并移除。本地 Docker 构建、启动、健康检查和清理闭环通过。

R2 云端部署仍需要用户提供云服务器、域名、DNS 和证书权限；R4 需要两名真实试用者。未获得这些外部资源前，不声称已上线或已有用户反馈。
