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

默认配置针对当前单一官方 `dreamina` CLI 登录账号：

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
- `/health` 和 `/admin/agent/status` 返回真实的排队数、活动数、总并发和账号状态。

## 未来接入高级会员账号池

通过 `DREAMINA_ACCOUNTS_JSON` 声明账号。每个官方 CLI 账号必须使用独立 OAuth 登录状态；推荐为每个账号提供一个能隔离登录目录的包装命令，并先分别执行 `user_credit` 验证身份。

```powershell
$env:DREAMINA_ACCOUNTS_JSON='[
  {
    "id": "vip-primary",
    "backend": "dreamina",
    "maxConcurrency": 1,
    "command": ["C:/dreamina-accounts/vip-primary.cmd"],
    "env": {}
  },
  {
    "id": "vip-secondary",
    "backend": "dreamina",
    "maxConcurrency": 1,
    "command": ["C:/dreamina-accounts/vip-secondary.cmd"],
    "env": {}
  }
]'
```

每个 `command` 会自动追加 `text2video`、`query_result` 等 CLI 参数。也可以使用 `backend: "legacy"` 配合独立的 `TOKEN_POOL_FILE`。不要单纯提高同一账号的 `maxConcurrency` 来模拟账号池；只有确认即梦上游允许后才应把单账号并发从 1 调高。

## 当前部署边界

当前队列和任务状态仍在单个 FastAPI 进程内，适合单机阶段，因此 Uvicorn 应保持一个 worker。准备水平扩容时，应将任务状态迁移到 PostgreSQL，将队列迁移到 Redis/Celery，再启动多个 API/worker 实例。

## Docker 后端部署

后端容器通过 `backend/.env` 注入认证密钥和管理员账号，通过本地目录持久化用户数据、输出文件和即梦 CLI 登录态：

```powershell
Set-Location backend
Copy-Item .env.example .env
# 编辑 .env，至少替换 DREAMINA_AUTH_SECRET 和 DREAMINA_ADMIN_PASSWORD
docker compose up -d --build
```

持久化目录：

- `backend/data`：用户、积分流水、上传素材和后端配置。
- `backend/outputs`：生成后的视频输出文件。
- `backend/dreamina-cli-home`：容器内 `HOME`，保存官方 `dreamina` CLI OAuth 登录态和 legacy token pool。

首次登录即梦 CLI 时，在同一组挂载下执行：

```powershell
docker compose run --rm backend dreamina login
docker compose run --rm backend dreamina user_credit
```

`backend/.env` 不应提交到 Git。默认管理员只会在 `backend/data/users.json` 不存在时创建；如果已经初始化过用户文件，修改 `.env` 中的管理员密码不会覆盖现有密码。

生产部署时还应在 `backend/.env` 中设置 `DREAMINA_CORS_ORIGINS`，例如：

```env
DREAMINA_CORS_ORIGINS=https://dreaminastudio.com,https://www.dreaminastudio.com
```

`DREAMINA_AUTH_TOKEN_TTL_SECONDS` 控制登录 token 有效期，`DREAMINA_LOGIN_RATE_LIMIT_WINDOW_SECONDS` 和 `DREAMINA_LOGIN_RATE_LIMIT_MAX_ATTEMPTS` 控制登录失败限流。

## 验证

```powershell
python -m unittest discover -s backend -p 'test_*.py' -v
npm run lint
npm run build
```
