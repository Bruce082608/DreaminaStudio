# Dreamina Studio

React + FastAPI 的 AI 长视频创作工作台。后端负责分镜规划、积分计费、即梦 CLI 账号调度和视频生成状态管理。

## 本地启动

```powershell
npm install
python -m pip install -r backend/requirements.txt

# 终端 1
Set-Location backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000

# 终端 2
npm run dev
```

## 即梦生成调度

默认配置使用项目镜像内置的 `jimeng-cli@0.3.9`（命令名为 `jimeng`）及其 token pool：

```powershell
$env:DREAMINA_ACCOUNT_CONCURRENCY='1'
$env:DREAMINA_MAX_PENDING_SCENES='1000'
$env:DREAMINA_PLANNING_CONCURRENCY='4'
$env:DREAMINA_MAX_PENDING_RUNS='500'
$env:DREAMINA_GENERATION_MAX_ATTEMPTS='3'
$env:DREAMINA_RETRY_BASE_SECONDS='2'
```

- 单账号默认只执行一个视频分镜，避免同一账号并发超限。
- 分镜规划默认最多同时调用 4 次模型，其余创作请求进入独立规划队列。
- 队列容量按“分镜数”计算；容量不足时确认接口返回 `503` 和 `Retry-After`，不会扣除积分。
- `429`、超时、连接错误及部分 `5xx` 会指数退避重试。
- 所有分镜最终失败时，系统自动退回本次积分。
- `/admin/agent/status` 返回真实的排队数、活动数、总并发和账号状态。

## CLI 与多账号配置

Docker 镜像只安装 `jimeng-cli`，不会假定系统中存在另一个 `dreamina` 可执行文件。后端配置中的 `backend: "legacy"` 代表当前内置的 `jimeng` 兼容层；`backend: "dreamina"` 仅用于你另行安装、并确认支持 `text2video`、`query_result`、`user_credit` 等命令的外部 CLI。

内置 CLI 可以在同一个 token pool 中轮换多个 token。需要完全隔离多个池时，通过 `DREAMINA_ACCOUNTS_JSON` 为每个账号设置独立的 `TOKEN_POOL_FILE`：

```json
[
  {
    "id": "pool-primary",
    "backend": "legacy",
    "maxConcurrency": 1,
    "command": ["jimeng"],
    "env": {"TOKEN_POOL_FILE": "/app/runtime-home/.jimeng/pool-primary.json"}
  },
  {
    "id": "pool-secondary",
    "backend": "legacy",
    "maxConcurrency": 1,
    "command": ["jimeng"],
    "env": {"TOKEN_POOL_FILE": "/app/runtime-home/.jimeng/pool-secondary.json"}
  }
]
```

将上述 JSON 压缩为一行后写入 `.env` 的 `DREAMINA_ACCOUNTS_JSON`。不要单纯提高同一账号的 `maxConcurrency` 来模拟账号池；只有确认即梦上游允许后才应把单账号并发从 1 调高。

## 当前部署边界

当前任务状态和积分账本持久化在单机 SQLite 中，执行队列仍属于单个 FastAPI 进程，因此 Uvicorn 应保持一个 worker。准备水平扩容时，应将状态迁移到 PostgreSQL，将队列迁移到 Redis/Celery，再启动多个 API/worker 实例。

## Docker 后端部署

后端容器以非 root 用户（UID/GID `10001`）运行，只把端口发布到宿主机 `127.0.0.1`。Nginx 是公网唯一入口；用户数据、输出文件和 CLI token pool 保存在三个宿主机目录中。

```powershell
Set-Location backend
Copy-Item .env.example .env
# 编辑 .env，必须设置非空的 DREAMINA_AUTH_SECRET 和 DREAMINA_ADMIN_PASSWORD
# 可使用 openssl rand -hex 32 生成 DREAMINA_AUTH_SECRET
docker compose up -d --build
```

`.env.example` 故意将这两个值留空，因此未配置凭据时 `docker compose` 会直接拒绝启动。生产密钥至少使用 32 个随机字符，管理员密码至少使用 12 个字符，并且两者不能相同。`.env` 不应提交到 Git。

持久化目录：

- `backend/data`：用户、积分流水、上传素材和后端配置。
- `backend/outputs`：生成后的视频输出文件。
- `backend/dreamina-cli-home`：容器内 `HOME`，保存 `jimeng-cli` token pool 和其他 CLI 状态。

Linux 主机首次启动前需要让非 root 容器用户拥有这些目录：

```bash
mkdir -p backend/data backend/outputs backend/dreamina-cli-home
sudo chown -R 10001:10001 backend/data backend/outputs backend/dreamina-cli-home
```

首次配置 CLI 时，在同一组挂载下登录并检查积分：

```powershell
docker compose run --rm backend jimeng login --region cn
docker compose run --rm backend jimeng token points --all
```

默认管理员只会在 SQLite 中不存在该邮箱时创建；如果账号已经初始化，修改 `.env` 中的管理员密码不会覆盖现有密码。

生产部署时还应在 `backend/.env` 中设置 `DREAMINA_CORS_ORIGINS`，例如：

```env
DREAMINA_CORS_ORIGINS=https://dreaminastudio.com,https://www.dreaminastudio.com
```

`DREAMINA_AUTH_TOKEN_TTL_SECONDS` 控制登录 token 有效期，`DREAMINA_LOGIN_RATE_LIMIT_WINDOW_SECONDS` 和 `DREAMINA_LOGIN_RATE_LIMIT_MAX_ATTEMPTS` 控制登录失败限流。

生产环境默认关闭公开注册（`DREAMINA_ALLOW_PUBLIC_REGISTRATION=false`）和无支付验签的自助充值（`DREAMINA_ENABLE_SELF_SERVICE_RECHARGE=false`），并限制单用户上传总量、同时生成数和每日任务数。确有开放注册需求时，应先配置验证码或邀请机制，再显式开启并根据业务容量调整 `.env` 中的配额。自助充值只能在接入支付订单、服务端验签回调和交易号唯一约束后开启。

Compose 默认限制容器使用 2 个 CPU、1 GiB 内存和 256 个进程，并轮转 JSON 日志。可在 `.env` 中用 `DREAMINA_CPU_LIMIT`、`DREAMINA_MEMORY_LIMIT`、`DREAMINA_PIDS_LIMIT`、`DREAMINA_LOG_MAX_SIZE` 和 `DREAMINA_LOG_MAX_FILES` 调整。容器根文件系统只读，只有上述持久化目录和内存中的 `/tmp` 可写。

健康检查使用 `/health/ready`，它会验证数据库、可写目录、调度器、CLI 及生成凭据；`/health` 只用于进程存活检查。未配置 DeepSeek 时后端使用本地确定性分镜器。只有明确接受“后台可用但真实视频生成暂不可用”时，才可设置 `DREAMINA_ALLOW_DEGRADED_GENERATION_READINESS=true`，此时 readiness 返回 `degraded`。可通过 `DREAMINA_HEALTHCHECK_PATH` 临时覆盖路径。

## 单服务器部署

`setup_server.sh` 面向 OpenCloudOS 8、CentOS 8 和 RHEL 8 的首次安装。它要求 Docker Engine、Compose、已构建的 `dist`，以及已填写的 `backend/.env`。脚本会先构建并验证后端，再切换前端；会拒绝空值、明显占位值、过短凭据以及已存在的 `dreamina_backend` 容器。旧版本若把数据放在容器 writable layer，升级必须先进入维护窗口、停止旧容器、创建回滚镜像，再复制和校验 `/app/data`，不能在线执行 `docker cp`。

```bash
npm ci
npm run build
sudo bash setup_server.sh
```

部署完成后可检查：

```bash
cd /var/www/dreamina_studio_backend
docker compose ps
curl --fail http://127.0.0.1:8000/health/ready
sudo nginx -t
```

## TLS 与代理边界

仓库中的 Nginx 配置只监听源站 HTTP `80`，没有硬编码任何不存在的证书路径。生产环境必须选择一种 TLS 方式：

- 在可信 CDN 或负载均衡器终止 TLS，并通过防火墙只允许该代理访问源站 `80`。边缘代理负责 HTTPS 跳转和 HSTS。
- 使用真实域名在源站运行 ACME 客户端（例如 Certbot 的 Nginx 集成）签发证书，再由 ACME 客户端生成 `443` 配置和 HTTP 到 HTTPS 跳转。`/.well-known/acme-challenge/` 已预留到 `/var/www/certbot`。

`dreamina_studio_tls.conf` 是 `dreaminastudio.xyz` 已签发 Certbot 证书后的生产模板。安装前必须确认其中证书路径真实存在，并始终先执行 `nginx -t`；首次签发证书前继续使用 HTTP 模板。

如果前面还有代理，应只对该代理的固定 CIDR 配置 Nginx `set_real_ip_from`、`real_ip_header X-Forwarded-For` 和 `real_ip_recursive on`。当前反向代理会用解析后的 `$remote_addr` 覆盖发往应用的 `X-Forwarded-For`，不会把客户端伪造的链继续传给后端。不要在没有访问控制的公网源站上盲目信任任意转发头。

## 验证

```powershell
python -m unittest discover -s backend -p 'test_*.py' -v
npm run lint
npm run build
Set-Location backend
docker compose config --quiet
```
