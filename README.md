# Dreamina Studio

React + FastAPI 的 AI 创作工作台，完整接入即梦官方 CLI（`dreamina`）的图像与视频生成能力。后端负责积分计费、即梦 CLI 账号调度和生成任务状态管理。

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

## 官方生成任务类型

工作台支持即梦官方 CLI 的全部面向用户生成命令（官方文档 v1.4.17 / 2026-08-18）：

| 任务类型 | 官方命令 | 输入素材 | 关键参数 |
| --- | --- | --- | --- |
| 文生图 | `dreamina text2image` | 无 | `--prompt`、`--model_version`（4.6/4.7/5.0/5.0Pro）、`--ratio` 或成对 `--width`/`--height`（互斥）、`--resolution_type`、`--generate_num` 1-10 |
| 图生图 | `dreamina image2image` | 1-10 张图片 | 同上（不支持 1k） |
| 图片放大 | `dreamina image_upscale` | 1 张图片 | `--resolution_type` 2k/4k/8k（4k/8k 需官方 VIP） |
| 文生视频 | `dreamina text2video` | 无 | `--prompt`、`--model_version`（Seedance 2.0 全系 + 2.5）、`--ratio`、`--video_resolution`、`--duration` |
| 图生视频 | `dreamina image2video` | 1 张首帧图 | 画幅由图片推断；支持 Seedance 2.0 全系 / 2.5 |
| 首尾帧 | `dreamina frames2video` | 首帧 + 尾帧 | `--first`/`--last`；画幅由首帧推断 |
| 全能参考 | `dreamina multimodal2video` | 图片/视频/音频 | 默认模型 ≤9 图 / ≤3 视频 / ≤3 音频；Seedance 2.5 ≤30/10/10 且允许纯音频，参考音视频 2-30 秒 |
| 智能多帧 | `dreamina multiframe2video` | 2-20 张图片 | 2 张用 `--prompt`/`--duration`；3+ 张逐段 `--transition-prompt`/`--transition-duration`（每段 1-8 秒，总时长 ≥2 秒）；`--video_resolution` 720p/1080p |

模型 × 分辨率 × 时长组合严格按官方能力矩阵校验（`backend/dreamina_capabilities.py` 为权威实现，前端 `src/config/creation.js` 镜像同一矩阵用于选项过滤）。要点：图像必须显式 `--resolution_type`、视频必须显式 `--video_resolution`；Seedream 5.0 Pro 支持 1.5k（已移除 1k）；Seedance 2.5 支持 480p/720p/1080p 与 4-30 秒；seedance2.0_vip 支持 4k。所有任务提交后统一走 `dreamina query_result --submit_id=... --download_dir=...` 轮询，失败任务不会显示为 querying。

## 积分定价

管理员在「积分与充值 → 模型上下架与积分定价」中可分别上下架六款视频模型、四款图片模型，以及智能多帧、图片放大服务。开关即时保存到 SQLite 元数据，重新上架恢复原有价格；定价修改仍由「保存全部定价」单独保存。默认全部上架，兼容已有部署，无需迁移数据库。

创作台标记并禁用下架模型，切换任务类型时优先选择已上架模型；打开的页面每 15 秒及重新获得焦点时同步状态，提交前再次刷新。后端对普通提交、AI 导演方案和估价统一校验，下架模型的新任务在扣费入队前返回 409；已创建的排队/生成任务以及原请求的幂等重试不受影响。管理员接口为 `GET /admin/models/availability`、`PATCH /admin/models/availability/{model}`（`{"enabled": false/true}`），公开只读状态为 `GET /models/availability`。

视频任务按「每 5 秒计费块 × 模型单价 × 分辨率倍率」计费；图像任务按「张数 × 模型/分辨率单价」计费。权威价格表在 `backend/billing.py`，前端 `src/config/creation.js` 仅作展示：

- 视频模型单价（积分 / 5 秒）：Seedance 2.5 = 130、2.0 VIP = 70、2.0 Fast VIP = 45、2.0 Mini = 30、2.0 = 15、2.0 Fast = 10。
- 视频分辨率倍率：480p/720p ×1、1080p ×2、4k ×4。
- 智能多帧：按转场总时长以 15 积分 / 5 秒计费（再乘分辨率倍率）。
- 文生图 / 图生图（积分 / 张）：4.6/4.7 → 2k=3、4k=6；5.0 → 2k=4、4k=8；5.0 Pro → 1.5k=6、2k=8、4k=16。
- 图片放大（积分 / 次）：2k=2、4k=6、8k=12。

计费在后端提交时校验并扣除；任务失败或超时未交付会自动全额退款。

## AI 导演上下文与思考强度

- 自动跟进按轮次处理：等待本轮所有镜头（包括等待站内队列的镜头）返回结果，再一次性通知 AI 导演处理全部失败镜头。导演逐个准备重试，整批准备完成后统一提交；已成功镜头不重复生成。
- 每个镜头最多自动重试 50 次。方案卡片显示全部尝试记录；导演查询方案状态时，每个镜头只拿到最近 5 次尝试，更早的只给出省略条数。导演仅回复但未调用重试工具时，未处理事件继续保留；导演接口暂时失败时按 30 秒递增退避、最长间隔 5 分钟继续跟进，恢复后自动继续，不消耗镜头重试次数。状态持久化在 SQLite，关闭浏览器不影响跟进。
- 被已废弃的每日配额暂停、且开启自动跟进的已确认旧方案会自动恢复；暂停期间仍同步实际生成结果。重试次数仅在创建生成任务成功后计数，准备批次或被拒绝提交不消耗次数；准备好与已提交分别返回状态。
- 全部镜头成功后再写交付消息；重试耗尽、账号授权/合规或余额等需要人工处理的问题会明确提示。用户仍可关闭自动跟进或点击「继续生成」。

- 单会话使用 1M（1,048,576 tokens）模型窗口：预留 131,072 tokens 给思考及回复、32,768 tokens 给系统指令和工具定义；开启图片输入时再为每次请求最多 12 张参考图预留 24,576 tokens。剩余的 860,160 tokens（关闭图片输入时为 884,736）是保留历史的预算。
- 本地用 cl100k 分词估算，中文大约比 DeepSeek 的实际计数高一倍，因此按 DeepSeek 返回的真实用量校准：每次请求前记下本地估算值，回复保存时和 DeepSeek 返回的 `usage.input_tokens` 一起存进该条回复的 metadata（只存在服务端，不发给模型）。之后取最近 6 次的实际/估算比值，加 10% 余量并限定在 0.3～1.5 倍之间，显示和裁剪用同一个系数。新对话、升级前的旧对话在第一次回复之前按未校准的估算处理，数值偏高、偏保守。
- 历史按校准后的 token 数裁剪，不再按 12 万字符提前裁剪。最近 3 个用户轮次保留完整工具内容，较早工具内容缩短，超出预算时按完整轮次删除最早历史，并保留最初需求。
- 用户在 AI 导演输入框选择 low / high / max，默认 high。发送时保存到当前会话，刷新恢复；后台失败重试与交付沿用该会话档位。后台管理页面只管理连接、密钥和模型，旧管理 API 的思考字段保留兼容。
- 输入框内显示保留历史与当前草稿的估算 token 占用和百分比（参考图已在预算里预留，不再单独计入）；100% 就是开始省略较早对话的位置。发生省略时显示「已省略 N 轮」，悬停可查看是否已校准、参考了几次实际用量。这仍是估算，不是 DeepSeek 的精确账单用量；回复完成、恢复会话、后台跟进后会刷新。
- 单会话默认可保存 10,000 条模型消息（含工具消息），可用 DREAMINA_STUDIO_AGENT_MAX_STORED_MESSAGES 调整；已有部署显式配置的值仍优先生效。

## 即梦生成调度

默认配置使用项目镜像内置的 `jimeng-cli@0.3.9`（命令名为 `jimeng`）及其 token pool：

```powershell
$env:DREAMINA_ACCOUNT_CONCURRENCY='1'
$env:DREAMINA_MAX_PENDING_SCENES='1000'
$env:DREAMINA_GENERATION_ESTIMATED_TASK_SECONDS='300'
$env:DREAMINA_GENERATION_RUN_TIMEOUT_SECONDS='21600'
$env:DREAMINA_GENERATION_MAX_ATTEMPTS='3'
$env:DREAMINA_RETRY_BASE_SECONDS='2'
```

- 按模型分流：Seedance 2.0 VIP、2.0 Fast VIP、2.0 Mini、2.5，以及文生图、图生图和图片放大直接并发提交，不等待站内普通队列；每个任务独立查询、交付和退款。
- Seedance 2.0、2.0 Fast 和智能多帧使用普通 FIFO 队列，每账号仅执行一个普通任务。一个普通任务可以与多个 VIP / 图片任务同时运行，双方不占用彼此的槽位。旧 `DREAMINA_ACCOUNT_CONCURRENCY` / 账号 `maxConcurrency` 字段仍兼容读取，但不再扩大普通模型单账号并发。
- 创作表单仅在上传/提交请求期间锁定；提交成功后即可编辑并再次生成，同参数再次点击也会创建新任务。AI 导演同样按模型分流，不会因前面的普通镜头等待而阻塞后面的 VIP / 图片镜头。
- `DREAMINA_MAX_ACTIVE_RUNS_PER_USER` 仅限制同时处理中的普通任务（含排队）；VIP / 图片任务不计入该额度。已取消站内每用户过去 24 小时的任务创建数量限制，旧 `DREAMINA_MAX_RUNS_PER_USER_PER_DAY` 环境变量不再生效；积分、全站待处理容量、账号授权与官方限流保护仍然生效。
- 队列容量按生成任务数计算；容量不足时提交接口返回 `503` 和 `Retry-After`，不会扣除积分。
- `429`、超时、连接错误及部分 `5xx` 会指数退避重试。
- 参考图上传阶段的瞬时失败会自动重新提交；站内排队不设超时，任务开始执行后再按生成交付期限持续查询官方结果，不会提前退款或释放普通模型槽位；并发模型不占用普通槽位。
- 只要最终结果（视频或图片）未能交付，系统自动全额退回本次积分。
- `/admin/agent/status` 返回真实的排队数、活动数、总并发和账号状态。

## CLI 与后台账号池

### 生成失败：AigcComplianceConfirmationRequired（4010）

这表示实际执行任务的即梦账号尚未完成部分模型要求的首次使用确认。管理员需要从失败任务的账号 ID（后端日志中的 `failed on account`）定位账号，使用同一账号登录即梦官网（Dreamina Web），进入对应模型的生成页面，按网页提示完成首次生成及合规确认后，再重新提交任务。站内用户账号、后台扫码登录和官方 CLI 登录均不能替代这项网页确认；多账号池应分别处理对应账号。

此错误不自动重试，未交付任务沿用全额退款流程。请保留原始 `logid` 以便向即梦排查。项目本地的提示修复不能代替管理员在官方网页上的实际确认。

依据：[官方 CLI 文档](https://lf3-static.bytednsdoc.com/obj/eden-cn/psj_hupthlyk/ljhwZthlaukjlkulzlp/dreamina_cli_beta/SKILL.md) 的 Important notes；2026-10-24 核对，文档明确要求此错误先完成 Dreamina Web 一次性授权后再重试。

### 用户端失败原因映射

2026-10-24 核查生产安装的官方 `dreamina version`：1.4.21，commit `89c725632a1b0eae7c75436a2690a4838f260261`，build time `2026-10-19T03:11:21Z`。核查所有生成子命令与 `query_result -h`，未提交收费生成任务。官方 skill 要求 `gen_status=fail` 时读取并说明 `fail_reason`；CLI 的 API 错误格式为 `api error: ret=..., message=..., logid=...`。上游原因是动态文本，官方没有在这些帮助/文档中提供穷尽的错误码表，不能据此宣称覆盖未来所有错误。

共享目录 `backend/generation_error_catalog.json` 由前端提示和 AI 导演通知共同使用，回归样本在 `backend/generation_error_samples.json`。已核实历史实际返回：`InputTextIpBlock`（提示词不符合平台规则）、`pre-TNS`（输入审核）、`post-TNS`（结果审核）、`upload phase, no file upload`（未成功上传文件）、`saveResourceRef fail`（资源保存失败）、`final generation failed`（最终生成阶段失败，官方没有更细原因）；另处理合规确认、会员/授权/余额、并发、限流、参数、网络、查询及交付异常。只有看到具体原因文本才映射，不凭孤立数字推测 4010/4013 等含义；不把账号风控误判为内容审核，不猜测为必须绑定剪映账号。

优先提取嵌套 `fail_reason`/`failure_reason`/`error_message`，忽略外层 `message=success`；新错误保留官方原因标识及错误码以供追踪，待有可靠释义后补充中文映射，不吞成笼统“生成失败”。官方没返回具体原因时明确显示“即梦未提供具体失败原因”。用户端不显示日志编号、内部路径和堆栈，后台仍保存完整原始输出和结果；退款提示仅反映真实已退金额。

Docker 镜像同时内置官方 `dreamina` CLI（安装到 `/usr/local/bin`，构建参数 `INSTALL_DREAMINA_CLI=false` 可跳过，离线部署时可挂载二进制并设置 `DREAMINA_CLI` 环境变量指向它）、旧版 npm `jimeng-cli`（构建期由 `patch_jimeng_cli.py` 打补丁，仅作兼容回退）、Chromium 和扫码登录辅助程序。后端优先调用官方 `dreamina` 入口，全部生成 argv 按官方 flags 构建。管理员进入后台“即梦账号”页面后可以：

- 创建一个账号栏位；每个栏位拥有独立的 `HOME`、Chrome profile 和 token pool。
- 点击“登录”启动 CLI 登录。容器使用无头 Chromium，并把登录页面作为受管理员鉴权保护的二维码画面返回后台；本地开发也会打开 Chrome 登录窗口。
- 扫码成功后自动检测 token pool，状态变成“已登录 / 空闲”后立即进入调度池。
- 随时停用账号；停用会阻止新任务进入该账号，已经开始的任务继续完成。
- 查看账号当前任务槽、健康状态、最近使用时间、失败数和冷却状态。

账号栏位和审计事件保存在 SQLite，登录文件默认保存在 `DREAMINA_JIMENG_ACCOUNTS_DIR`。任务执行前创建 SQLite 租约：普通任务按账号单并发互斥，并发模型独立登记、不计入普通槽位；两类都防止同一镜头重复执行。旧租约缺少分流标志时按普通任务处理；崩溃后的租约自动过期回收，无需数据库结构迁移。

`DREAMINA_ACCOUNTS_JSON` 仍作为旧部署的启动配置兼容入口。启动时其中的账号会自动登记到后台账号池，之后可以直接在后台启用、停用或重新登录。

## 当前部署边界

后台“服务配置 → 默认视频模型”同步到创作台：首次进入和新建项目使用当前配置，文生视频、图生视频、全能参考和首尾帧共享此默认值。已打开的页面在重新聚焦或最多 15 秒后同步；用户手动选择的模型、历史任务恢复的模型保持原样。默认模型下架时自动回退到该任务已上架的模型；全部下架时禁止提交。图片任务和智能多帧不受此视频默认值影响。公开的 `/models/availability` 仅额外返回 `defaultVideoModel`，不会公开管理员的服务连接配置。未显式指定模型的生成请求及 AI 导演估价/计划也遵循同一后台默认值。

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

- `backend/data`：用户、积分流水、上传素材、账号池状态和各账号的隔离登录目录。
- `backend/outputs`：生成后的视频与图片输出文件。
- `backend/dreamina-cli-home`：容器内 `HOME`，保存官方 `dreamina` CLI 登录态、旧版 `jimeng-cli` token pool 和其他 CLI 状态。

Linux 主机首次启动前需要让非 root 容器用户拥有这些目录：

```bash
mkdir -p backend/data backend/outputs backend/dreamina-cli-home
sudo chown -R 10001:10001 backend/data backend/outputs backend/dreamina-cli-home
```

首次配置 CLI 时直接进入后台“即梦账号”页面创建栏位并扫码，不需要进入容器手工执行登录命令。

默认管理员只会在 SQLite 中不存在该邮箱时创建；如果账号已经初始化，修改 `.env` 中的管理员密码不会覆盖现有密码。

生产部署时还应在 `backend/.env` 中设置 `DREAMINA_CORS_ORIGINS`，例如：

```env
DREAMINA_CORS_ORIGINS=https://dreaminastudio.com,https://www.dreaminastudio.com
```

`DREAMINA_AUTH_TOKEN_TTL_SECONDS` 控制登录 token 有效期，`DREAMINA_LOGIN_RATE_LIMIT_WINDOW_SECONDS` 和 `DREAMINA_LOGIN_RATE_LIMIT_MAX_ATTEMPTS` 控制登录失败限流。

生产环境默认关闭公开注册（`DREAMINA_ALLOW_PUBLIC_REGISTRATION=false`）和无支付验签的自助充值（`DREAMINA_ENABLE_SELF_SERVICE_RECHARGE=false`），并限制单用户上传总量和普通模型同时生成数，不限制每日任务创建数量。确有开放注册需求时，应先配置验证码或邀请机制，再显式开启并根据业务容量调整 `.env` 中的配额。自助充值只能在接入支付订单、服务端验签回调和交易号唯一约束后开启。

参考素材配额（`DREAMINA_MAX_UPLOADS_PER_USER`，默认 60，需高于单任务最大素材数：seedance2.5 全能参考 50 个）之外，系统会自动清理孤儿素材：未被任何任务引用且超过宽限期（`DREAMINA_REFERENCE_CLEANUP_GRACE_SECONDS`，默认 24 小时，用于保护尚未提交的草稿素材）的上传会被定期清扫（`DREAMINA_REFERENCE_CLEANUP_INTERVAL_SECONDS`，默认 12 小时）；上传触顶时也会先为该用户即时清理一次再判定。删除历史任务会立即回收其专属素材。官方即梦平台不存在账号级素材数量限制，此配额纯属站内存储保护。

Compose 默认限制容器使用 2 个 CPU、1 GiB 内存和 256 个进程，并轮转 JSON 日志。可在 `.env` 中用 `DREAMINA_CPU_LIMIT`、`DREAMINA_MEMORY_LIMIT`、`DREAMINA_PIDS_LIMIT`、`DREAMINA_LOG_MAX_SIZE` 和 `DREAMINA_LOG_MAX_FILES` 调整。容器根文件系统只读，只有上述持久化目录和内存中的 `/tmp` 可写。

健康检查使用 `/health/ready`，它会验证数据库、可写目录、调度器、CLI 及生成凭据；`/health` 只用于进程存活检查。只有明确接受“后台可用但真实视频生成暂不可用”时，才可设置 `DREAMINA_ALLOW_DEGRADED_GENERATION_READINESS=true`，此时 readiness 返回 `degraded`。可通过 `DREAMINA_HEALTHCHECK_PATH` 临时覆盖路径。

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

## 代码结构

后端按领域分层（`backend/`），`main.py` 只是组合根：

- `app_config.py`：环境变量、路径与 StateStore 单例
- `schemas.py`：全部 Pydantic 模型
- `runtime_state.py`：进程内缓存与协调原语（SQLite 仍是持久化事实源）
- `auth.py` / `deps.py`：密码哈希、令牌（含 tokenVersion 吊销位）、限流、签名 URL 与鉴权依赖
- `billing_service.py` / `settings_service.py` / `notification_service.py` / `agent_service.py`：业务服务层
- `routes/{auth,billing,admin,agent,ops}_routes.py`：按域分组的 APIRouter
- `metrics.py`：Prometheus 文本格式指标（`GET /metrics`，需管理员令牌）
- `event_bus.py`：进程内发布/订阅总线，驱动 `/notifications/stream` 与 `/agent/events` 两条 SSE

前端入口 `src/App.jsx` 是轻量壳（React.lazy + Suspense 按路由分包）：

- `src/pages/{AuthPage,AdminPage,WorkspacePage}.jsx`：各页面组件
- `src/utils/{appConstants,queueFormat}.js`：共享常量与格式化函数（`routes/formatters/session` 已迁移为 TypeScript，`npm run typecheck` 严格检查）
- `src/components/`：跨页面复用组件

## 开发引导与验证

首次开发环境引导（创建 `backend/.venv` 并安装前后端依赖）：

```bash
bash scripts/bootstrap.sh      # macOS / Linux
# 或 Windows：powershell -File scripts\bootstrap.ps1
```

日常验证使用 Makefile（与 CI 相同的检查）：

```bash
make verify        # lint + typecheck + 前端测试 + 后端测试 + 生产构建
make test-backend  # 仅后端（必须在仓库根目录运行）
make compose-check # 校验 docker compose 配置
```

运维辅助脚本：

- `scripts/backup_database.py`：在线备份 SQLite（`--keep N` 保留份数，默认写入 `backend/backups/`），建议加入 cron。
- 设置 `DREAMINA_LOG_FORMAT=json` 可将后端日志切换为单行 JSON，便于日志采集。
- `GET /metrics`（管理员鉴权）输出 Prometheus 指标：调度器队列/重试计数、账号容量、按状态统计的任务数、用户数与进程运行时长。
- 会话吊销：`POST /auth/revoke-sessions`（本人换发新令牌）与 `POST /admin/users/{id}/revoke-sessions`（管理员强制下线）。
- `GET /agent/events`（用户鉴权）推送任务状态更新；`GET /notifications/stream` 改为事件总线驱动，不再逐连接轮询数据库。

## 验证（CI 等价命令）

```powershell
python -m unittest discover -s backend -p 'test_*.py' -v
npm run lint
npm test
npm run build
Set-Location backend
docker compose config --quiet
```
