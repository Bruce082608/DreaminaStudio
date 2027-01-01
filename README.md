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

短时浏览器检查可用 `npm run test:browser`，Playwright 会在测试结束时关闭由它启动的 Vite。手动预览结束后，在对应终端按 `Ctrl+C` 停止预览和临时后端。

## 找灵感

工作台顶部的「找灵感」可以按《绝区零》角色或关键词查找 B 站候选。关注关键词以后，打开面板时会自动查找。提交参考视频链接、视频文件或字幕稿，生成剧情、时间轴、可能的看点和新剧场点子。可添加评论与弹幕观察作为证据。拆解表单中的「创作方向」会指导新点子的生成。报告可以切换查看「内容拆解」和「创作点子」。

在报告的点子下点「编辑制作简报」，可以单独修改给导演的创作方向、出演角色和补充要求。可从素材库选择角色图和场景图，为角色图标注对应人物。也可以上传新图并保存到「角色」分类。点击「交给 AI 导演」会创建新对话，把简报和所选图片带入草稿，确认后再发送。

- 官方 DeepSeek 配置优先，复用「后台 → 服务配置 → AI 导演」的密钥，或同一套 `DEEPSEEK_API_KEY` 环境配置。Base URL 使用 `https://api.deepseek.com`（可带 `/v1`），搜索调用官方 Search API，拆解使用 `deepseek-flash`。B 站搜索来自网页索引，B 站和抖音原链接可以作为报告出处。
- 粘贴可用于分析的 B 站普通视频或 `b23.tv` 分享短链接后，后端通过 yt-dlp 获取公开音画和字幕，支持链接指定的分 P，自动合并并拆解。Linux amd64 镜像内置 BBDown Next，当 yt-dlp 无法读取时会自动尝试备用下载器。下载临时文件在分析素材准备完毕后自动清理。音画不可用时会提示原因，并使用能取得的字幕或网页资料。
- 视频来源支持粘贴 B 站或抖音的完整分享文案，系统会提取其中第一个受支持的作品链接。抖音链接可通过 DeepSeek Fetch 读取公开页面与可见字幕。配置 `DREAMINA_INSPIRATION_SNAPANY_API_KEY` 后，系统也会尝试通过素材服务获取抖音和 B 站音画。也可手动提供本地视频或字幕。
- 视频输入需要 FFmpeg 和 FFprobe（Docker 镜像已包含），最长 120 秒、最大 100 MB。DeepSeek 路线在本地抽取带时间的关键帧，优先使用可取得的字幕，否则用同一密钥分段转写音轨。转写时间以音频段为准。默认每账号近 24 小时可拆解 8 次，由 `DREAMINA_INSPIRATION_DAILY_LIMIT` 配置。
- 没有可用的官方 DeepSeek 配置时，可以继续用 `DREAMINA_BRAVE_SEARCH_KEY` 搜索，或用 `DREAMINA_INSPIRATION_API_KEY` 走百炼整段音画分析。百炼的默认模型是 `qwen3.8-omni-flash`，接入端点可用 `DREAMINA_INSPIRATION_BASE_URL` 配置。
- 分析任务和结果保存到 SQLite。参考视频沿用上传配额和素材清理机制。关闭面板后分析继续，之后可以从「最近拆解」打开报告。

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

视频任务按「每 5 秒计费块 × 模型单价 × 分辨率倍率」计费；图像任务按「张数 × 模型/分辨率单价」计费。运行时以线上 SQLite 元数据为唯一权威事实源，其次读取 `DREAMINA_PRICING_FILE`（默认 `backend/data/pricing.json`，不提交到 Git）；`backend/billing.py` 仅保留结构模板与非严格模式下的初始启动默认值，前端 `src/config/creation.js` 不再硬编码站内售价，未拉取到服务端报价前显示加载占位：

- 公开只读定价接口：`GET /pricing`（模型定价）与 `GET /billing/packages`（公开充值套餐）。本地开发或核算成本时可执行 `npm run pricing:sync`（或 `python scripts/sync_live_pricing.py --url https://dreamer3.com --print`）将线上实时定价同步到 `backend/data/pricing.json`。
- 管理员在「后台 → 积分与充值」可通过「导出价格 JSON / 导入价格 JSON」（`GET/PUT /admin/pricing/snapshot`）整包备份或恢复模型定价与 5 档充值套餐；保存后会自动镜像一份到 `backend/data/pricing.json`。
- 生产环境遇到损坏的数据库定价时会拒绝回退默认价格（返回 503）；确认线上配置完整保存后，可在 `.env` 开启 `DREAMINA_REQUIRE_STORED_PRICING=true` 禁止任何冷启动回退默认值。
- 初始种子参考（仅在未配置线上价格时用于本地/测试初始化）：Seedance 2.5 = 130、2.0 VIP = 70、2.0 Fast VIP = 45、2.0 Mini = 30、2.0 = 15、2.0 Fast = 10；分辨率倍率 480p/720p ×1、1080p ×2、4k ×4；智能多帧 15 积分 / 5 秒；文生图/图生图 4.6/4.7 (2k=3/4k=6)、5.0 (4/8)、5.0 Pro (1.5k=6/2k=8/4k=16)、5.5 (1.5k=4/2k=6，走即梦新版通道且默认下架)；图片放大 2k=2、4k=6、8k=12。

计费在后端提交时校验并扣除；任务失败或超时未交付会自动全额退款。

## 在 AI 导演中使用本机模型

在「网站权限」选择「全托管 · 视频制作」可把本机 Agent 设计的分镜交给站内导演后台。此模式开放账号内的用户级查询和 `direct_production`，不开放普通生成、管理或删除接口。随消息选中的本机图片会上传到本站，素材库图片沿用原 ID。请在交接前保留网页，方案受理后后台独立运行，最新卡片可在本机对话中重新打开，完整记录也在「AI 导演」。本机桥接 1.5.0 可以用 `studio_run_status(action_id=...)` 查询方案的验收与交付，`run_id` 仍查询单条生成。

在「AI 导演」输入框打开「导演模型」，首次选择「本机 Agent」后按提示连接电脑。已配对时，菜单直接列出本机可用的 Claude Code、Codex、DeepSeek Harness（dsh）等选项。选中后可以直接输入，首次发送会在当前工作文件夹新建对话，也可点开历史会话继续。需要确认的操作在网页上确认，回复里的代码块可以直接「填入创作台」。

通过面板顶部的同一模型菜单切回「正常」或「无审查」。本机会话和站内会话各自保留，切换不会把消息、草稿、参考图自动发给另一个模型。切换前有未发送的纯文字时，在本机新对话中点「带入站内草稿」可先填入文字，仍需自己点发送。模型和配对偏好按站点及账号保存。电脑断开后，选择「本机 Agent」可利用原配对重新连接。

```text
浏览器 ──HTTPS──> 网站（只转发） <──HTTPS 长轮询── 桥接程序（用户电脑） ──ACP──> Claude Code / Codex / dsh
```

- **首次连接**需要 Node.js 22+。Windows 用户点击「本机 Agent → 开始连接 → 复制授权码并下载助手」，在目标电脑双击 `Dreamina-Agent-Setup.cmd`，把授权码粘贴到弹窗并确认。下载文件只包含公开站点地址和安装逻辑。macOS / Linux 或偏好手动设置的用户可在「终端连接与高级设置」复制一次命令。默认设置会安装快捷启动，连接后可关闭窗口。
- **断开与重连**。电脑栏和会话栏的「断开」会结束当前桥接和它启动的 Agent，保留配对、配置与历史。已提交的站内任务不会被撤回。Windows 在同一台电脑的授权浏览器点击「重新连接」，按系统提示允许打开应用。也可以双击用户目录里的 `Dreamina Agent.cmd`（Windows）或 `Dreamina Agent.command`（macOS / Linux，部分文件管理器需选择运行）。「移除」会撤销整台电脑的配对。
- **升级旧版**。先在新版网页断开，展开「设置快捷启动」，下载助手或运行升级命令，原配对无需再次授权。前后端需同步更新。后端通过终止对应进程实例的长轮询实现断开，兼容旧版的 409 退出逻辑。
- **回答提问**。桥接 1.3 支持 ACP 表单。问题固定在输入框上方，可选择选项、填写补充说明或拒绝。回答需要主动提交，完全访问不会代答。Codex 的异步问题允许边处理边回答，任务先完成时可将回答作为新消息发送。旧桥接的文字选项可作为快捷回复，无法恢复原始表单请求。
- **处理中插话**。支持 `_session/steering` 的 Codex 和 Claude Code 可直接按 Enter 补充要求，保留当前工具授权。停止按钮独立保留。不支持即时插话的 Agent、斜杠命令或明确返回 `promptRequired` 的请求会进入当前页面的待发送队列，可撤回。请保留当前对话，离开会清空队列。停止任务会暂停待发送消息，未确认送达的消息不会自动重发。
- **本机成果**。桥接 1.4 支持在回复里直接显示 Markdown 图片，点开音视频、纯文本、字幕与独立 HTML，下载原件或打包文件。升级后重新打开原会话即可解析历史回复，无需重新生成。图片滚动到可见区域时加载，其他文件点击才传输。电脑须保持在线，原文件须仍在会话目录内，且该目录位于默认工作区或本机 `--dir` 允许的目录下。网页只可按当前会话回复中的文件编号请求，不提供任意路径读取。文件经过站点分块中转并逐块校验，不保存为网站资产。浏览器单文件上限 512 MiB，超过 12 MiB 的文本或 HTML 直接下载。
- **交互预览部署**。`public/agent-preview.html` 由专用 Nginx 路由提供，仅这个隔离页面允许内嵌脚本。网页主体继续禁止嵌入。交互 HTML 需自带资源，外部网络请求和内嵌下载受限，可从预览顶部下载原件。更新站点时同步发布 Nginx 中的 `location = /agent-preview.html` 和桥接程序。`scripts/release/pack.sh` 会打包该路由，发布脚本在现有配置中补充缺失的路由并校验响应头。
- **本机设置**。浏览器按站点、账号和电脑记住 Agent，并为每个 Agent 记住工作文件夹。桥接 1.2 在 `~/.dreamina-agent/config.json` 中保存当前配对的模型和思考强度选择，只应用到新对话。旧对话沿用各自设置。`--dir <文件夹>` 添加允许新建对话的目录。`--install` 会保存启动文件，并在 Windows 当前用户下注册 `dreamina-agent://`，不设置开机自启。`--install --agent dsh` 可限定快捷启动启用的 Agent，`--agent` 可重复。`--background` 仅本次后台运行，`--uninstall` 移除快捷启动并保留配对。不带参数运行 `node "$HOME/dreamina-agent-bridge.mjs"` 可在前台查看诊断。
- **DeepSeek Harness** 使用官方 `dsh --profile acp`。Windows 可自动找到默认安装目录中的桌面版 CLI。新对话在默认 API 通道、未设置 `DEEPSEEK_API_KEY` 且没有手选偏好时，优先选用 Harness 列出的账号 Flash 模型。桌面登录与 API Key 分属两个通道，已有对话可以在输入框上方切换到登录账号。切换模型不会自动重发消息。
- **素材库参考图**。选择本机模型后点「素材库」，可按名称、角色或场景筛选。也可以从资产库拖入图片，或点击素材卡片上的「发给 AI 导演」。本地图片和库内图片合计每条最多 4 张。支持识图的 Agent 会收到从原图缩放编码的图片和素材信息。DeepSeek Harness 等不支持图片的 Agent 只接收名称、分类和素材 ID，可用 `imageIds` 引用已有素材，无法直接看图。选图不会自动上传、发送消息、改变网站权限或提交生成。
- **桥接程序** `public/downloads/dreamina-agent-bridge.mjs` 是随前端发布的单文件脚本，通过 [Agent Client Protocol](https://agentclientprotocol.com) 驱动 Agent。首次使用 Claude Code / Codex 时按需用 npm 把适配器装到 `~/.dreamina-agent/adapters`，版本固定在 `PRESETS`。其他支持 ACP 的 Agent 可写进 `~/.dreamina-agent/config.json`，格式见 `--help`。
- **授权**。授权码中的密钥由浏览器生成，只存在浏览器和那台电脑上，不发给服务器。每条指令都带签名。网页快捷启动链接只允许当前配对在两分钟内启动一次，不包含密钥、服务器地址或任意参数。换浏览器或手机时，需在目标电脑上再授权一次。能修改网站前端代码的人仍可以冒用已授权的浏览器，请保护好发布权限。
- **切换账号或服务器**。运行中可为同一账号追加浏览器。换账号或服务器前，请在原网页点「断开」或在前台窗口按 Ctrl+C 停止桥接，等待电脑离线，再运行新网页提供的连接助手或命令。换绑会清除旧浏览器授权、模型偏好和默认完全访问偏好，本机 Agent 的历史和工作目录仍保留。
- 网页的「权限模式」控制本机文件、命令和网络。首次连接可勾选「记住完全访问」。已有配对停止旧桥接后用 `node "$HOME/dreamina-agent-bridge.mjs" --default-full-access` 启动一次即可记住。使用 `--restricted` 恢复默认限制，`--allow-full-access` 只在本次启动允许选择完全访问。请只在可信电脑和浏览器上启用。每次重新启动会使用本机默认值。
- 「网站权限」可以关闭、仅读取或读写。读写允许按当前账号权限提交任务、消耗积分、修改和删除数据。只有超级管理员能使用超级管理员接口。服务端继续执行角色、二次验证和资源归属检查。网站权限仅限制这组工具，拥有本机完全访问的 agent 仍可使用其他本机工具。
- 「工作记忆」独立于网站工具。在默认工作区开启，随每条非斜杠命令的消息附加最新预设、积分和创作信息。内容会进入所选 agent 的上下文和本机对话历史。关闭后不再附加新数据，旧消息仍保留。
- 桥接通过本地管道为每个 ACP 会话提供 `dreamina_studio` MCP 工具。使用 `studio_search` 获取可用操作，`studio_schema` 查看参数，`studio_call` 执行，`studio_result` 查看长结果。桥接 1.4.1 新增 `studio_run_status`，可在本机等待最多 30 秒后查询任务，无需控制浏览器窗口。`follow_retry` 只选择查看的任务，不修改自动重试。需要上传时在网页添加文件，表单字段使用 `@file:0` 等引用。账号密码、两步验证和登录令牌管理保留在网页。添加站内业务接口后运行 `python scripts/export_agent_tools.py` 更新目录，使用 `--check` 验证。
- **网站工具回传**。请保持授权网页打开，可以切换标签页。使用新版网页和桥接 1.4.1 时，断线后网页会补收本轮未确认的请求，已执行操作只补发结果。刷新或关闭网页后，用原浏览器打开仍在运行的对话，点击「在此页恢复网站工具」。恢复沿用原权限，原页失去本轮授权，已选文件不会转移。若写入结果不明，先核对任务或数据，避免重复提交。
- **数据**：对话内容经过服务器内存转发，不写入数据库或日志。数据库的 `local_agent_bridges` 表只存连接令牌的哈希和电脑名称。
- **已知差异**：不要同时在网页和桌面给同一个对话发消息。桌面上新发的内容要点「同步」才会出现在网页。官方 dsh 的 ACP 不回放历史，也不收图片，网页只显示从网页发出的消息，但之前的上下文仍然有效。
- **开关**：`DREAMINA_LOCAL_AGENT_ENABLED`（默认开）、`DREAMINA_LOCAL_AGENT_ADMIN_ONLY`（默认关，开启后仅管理员可用）。
- **第三方条款**：用户使用自己安装、自己登录的 agent，网站不接触登录凭据，也不代付用量。面向公众开放 Claude Code 接入前，请先核对 [Claude Code 的使用条款](https://code.claude.com/docs/en/legal-and-compliance)：Anthropic 不允许第三方产品代用户转发 Pro / Max 订阅额度的请求，产品接入应使用 API Key。

代码在 `backend/local_agent.py`、`backend/routes/local_agent_routes.py`、`src/components/LocalAgentConnection.jsx`、`src/components/LocalAgentPane.jsx`、`src/utils/localAgent.js`，测试在 `backend/test_local_agent.py`、`tools/agent_bridge/`、`tests/browser/local-agent.spec.ts`。

## 即梦新版通道：jimeng-novel（即梦短剧 CLI）

官方 `dreamina` CLI 已停止迭代，新模型与新功能只在 `jimeng-novel` 提供。本站把它接成一条独立通道（provider `novel`），与原有 `dreamina` 通道并存：

- **账号登录**　在无桌面钥匙串的 Linux 容器中，账号池里的每个账号在自己的目录内另存一份 jimeng-novel 登录。后台「即梦账号」页点「短剧 CLI 授权」，在已登录该即梦账号的浏览器里打开授权链接确认即可；授权链接与验证码只在内存里展示，不落库。
- **独立并发**：每个账号在这条通道上可同时执行 `DREAMINA_NOVEL_ACCOUNT_CONCURRENCY`（默认 3）个任务，不占用 dreamina 的普通模型槽位。
- **不会重复提交**：每个任务在该账号的月度画布里对应一个固定键的节点（`ds/<任务>/<镜头>-a<第几次>`），节点引用在提交前就写入数据库；进程重启、提交超时或登录失效后都是「查询原节点」，不会再建一个付费任务。
- **默认全部下架**：新模型与两项后续服务的价格是按官方报价推算的暂定值，请在后台「模型管理 > 即梦新版通道」核对价格后再逐个上架。没有账号完成短剧 CLI 授权时，这些模型对用户不可见。

模型与官方报价（即梦积分 / 5 秒，2026-11-14 用 `jimeng-novel credit estimate` 实测；本站按秒线性计费，默认站内价见 `backend/billing.py`）：

| 站内模型 | 分辨率 | 时长 | 官方报价 | 说明 |
| --- | --- | --- | --- | --- |
| `novel_seedance2.5` | 480p / 720p / 1080p / 4k | 4-30 秒 | 60 / 100 / 320 / 495 | 支持首尾帧、全能参考（图 30 / 视频 10 / 音频 10） |
| `novel_seedance2.5_flash` | 480p / 720p | 4-30 秒 | 45 / 95 | 参考：图 10 / 视频 5 / 音频 5 |
| `novel_seedance2.5_draft` | 480p（固定） | 4-30 秒 | 45 | 样片，7 天内可转 1080p 正片；不支持参考音频 |
| `novel_seedance2.0_vip` | 480p-4k | 4-15 秒 | 40 / 70 / 165 / 400 | |
| `novel_seedance2.0fast_vip` | 480p / 720p | 4-15 秒 | 15 / 30 | |
| `novel_seedance2.0mini` | 480p / 720p | 4-15 秒 | 25 / 30 | 仅文生视频与全能参考（无首尾帧） |
| `novel_wan3.0` | 480p / 720p / 1080p | 4-30 秒 | 35 / 70 / 165 | 无 21:9；参考：图 10 / 视频 5 |
| `novel_happyhorse1.1` | 720p / 1080p | 3-15 秒 | 70 / 90 | 仅文生视频与图片参考，必须选比例 |
| `5.5`（Seedream 5.5） | 1.5K / 2K | — | 4 / 6（每张） | 仅按比例出图，一次最多 4 张 |
| `novel_happywan` | 480p / 720p / 1080p | 4-45 秒 | 待核价 | 支持首尾帧、全能参考（图 50 / 视频 10 / 音频 10） |
| `novel_happywan_prime` | 480p / 720p / 1080p | 4-45 秒 | 待核价 | 同上，价格更高 |
| `novel_kling4.5` | 1080p | 3-45 秒 | 待核价 | 可灵 4.5 Preview，支持首尾帧，无多素材参考 |
| `novel_kling4.5_draft` | 480p（固定） | 3-45 秒 | 待核价 | 样片，可转 1080p 正片（`novel_kling4.5_final`） |
| `novel_kling4.0` | 720p / 1080p | 3-30 秒 | 待核价 | 支持首尾帧；参考：图 10 / 视频 5 |
| `novel_pixverse_v7` | 480p / 720p / 1080p / 2K | 4-30 秒 | 待核价 | 参考：图 30 / 视频 5 / 音频 5；无 21:9 |

HappyWan、可灵、PixVerse 于 2026-12-26 加入（需要 CLI 1.0.14 及以上，镜像已升到 1.0.24）。模型 ID 与分辨率来自[官方 CLI 教程](https://jimeng.jianying.com/tutorials/drama-cli)，时长、比例和参考数量取自厂商公开规格中较保守的一侧，站内价格是占位值，上架前请先按下一节核对。

### 检测和添加官方新模型

后台「积分与充值 → 模型定价 → 官方新模型」点「检测新模型」。服务器用一个已完成「短剧 CLI 授权」的账号读取官方目录、参数和 5 秒报价，只用免费的查询命令（`model list`、`model describe`、`credit estimate`），不建节点、不扣积分。检测在后台运行，可以离开页面。

- **可添加**：站内没有的视频和图片模型。表单按官方参数预填，价格按报价的 1.3 倍建议；核对后点「添加到站内」。新模型默认下架，在下方打开开关后所有打开的页面会在 15 秒内看到它，不需要改代码、重新构建或重启。
- **参数与官方不同**：站内已有、但官方参数变了的模型，可以核对后更新，上下架状态不变。
- `model describe` 的返回格式没有公开文档。识别不到的参数会留空并提示，表单里附官方原文供对照。
- 官方 CLI 有新版本时会提示。部分新模型要先升级镜像里的 CLI（修改 `backend/Dockerfile` 的版本、地址和 sha256）才能生成。

添加的模型存在数据库（`novel-model-registry-v1`），启动时由 `novel_model_catalog.py` 重新载入，并通过 `GET /creation-contract` 下发给网页和 Android。命令行也能核对，但不能添加：

```bash
docker compose exec backend python novel_catalog_check.py                 # 全部视频模型
docker compose exec backend python novel_catalog_check.py novel_kling4.5  # 单个模型
```

### 通道欠费或失效时的锁定

上游返回账户类错误（余额不足、欠费、密钥无效、模型未开通、会员权限不足）或登录失效时，相关模型会对所有人锁定，不再接受提交：

- **用户**：模型显示「维护中」并且不能选择，悬停提示「服务器功能维护中，请稍等」。接口、失败任务的原因和 AI 导演也只给出这句话。
- **管理员**：站内通知和 QQ 群告警给出真实原因；创作台的悬停提示和「模型定价」页顶部也能看到。
- **范围**：方舟和 MiniMax 按整个通道锁定；即梦账号要全部不可用才会锁定；「模型未开通」「会员权限不足」只锁定那一款模型。
- **恢复**：在「模型定价」页点「已处理，恢复使用」；更换方舟或 MiniMax 的 API Key；即梦账号充值后自动恢复（每 `DREAMINA_PROVIDER_RECOVERY_INTERVAL_SECONDS` 秒复查余额，默认 180）；或者锁定前已排队的任务重新提交成功。方舟和 MiniMax 没有接入余额查询，充值后需要手动恢复。

锁定状态存在数据库（`provider-locks-v1`），重启后仍然有效，代码在 `provider_health.py`。

打开已完成视频，在预览区点击「视频超分」或「转正片 / 超分」即可发起后续处理。每项服务独立计费，任务失败可退款（`sourceRunId` 指向原任务）。

- **样片转正片**：对 7 天内完成的 Seedance 2.5 或可灵 4.5 样片生成 1080p 正片，两者分别定价和上架，沿用样片的提示词、参考与时长。只能在生成样片的那个账号上执行，同一样片只能转一次。接口 `POST /agent/runs/{id}/follow-ups`，`{"kind": "finalize"}`。
- **视频超分**：把站内任意已完成视频提升到 720p / 1080p / 2K / 4K，版本为快速 / 标准 / 影院（4K 不支持标准版），按「每秒单价 × 视频秒数」计费。`{"kind": "upscale", "resolution": "1080p", "mode": "fast"}`。官方无法预估此项价格，只有快速版有实测数据（约 1 即梦积分 / 秒），其余档位请先小量验证再上架。

每条任务的官方报价与实扣即梦积分会写入服务日志并记录在镜头上（`providerEstimatedCredits` / `providerCredits`），用于校准站内价格。

已验证与待验证：直接生成（图片、首尾帧视频）、官方报价、视频超分、登录流程已在 jimeng-novel 1.0.6 上用真实账号核对；样片转正片按官方文档实现，尚未做付费实测；Linux 容器内「登录落在账号目录、多账号互不串号」已确认存储位置，但需要在服务器上完成一次真实授权后复核。Windows 本机开发时 CLI 把登录存进系统凭据管理器，多个目录会共用同一份登录。

**在原生 Windows 上运行后端** 时，同一服务用户最多开放一个短剧 CLI 账号。首次启动只有一个栏位时会记住该编号。初次有多个栏位时，先核对实际登录，按「后台 → 即梦账号」名称下方的编号设置 `DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID`（例如 `primary`），重启后端。不能确认、编号无效、删除原栏位或更换时仍有原账号的未结短剧订单，都会暂停短剧通道，不影响普通即梦任务。核对完原账号的历史订单和系统登录后才能切换。不要让多套后端共用同一 Windows 服务用户。Windows 桌面客户端连接 Linux 后端时按服务器平台处理。

## 按条计价通道：MiniMax H3、火山方舟 Seedance 2.0 与本地 Wan2.2

与即梦模型并列，各走独立队列，不占即梦账号槽位。创作台的模型菜单按通道分两级：先选「即梦 / MiniMax / 方舟 / 本地」，再选具体模型（「本地」仅管理员可见）。

- **MiniMax**（`minimax_h3` / `_highspeed` / `_lite` / `_max`）：调用 MiniMax 官方视频生成 v2 接口（`POST /v2/video_generation`，查询 `GET /v2/query/video_generation/{task_id}`），默认国内站 `https://api.minimax.cn`。报价：`积分 = ceil((输出秒数 × 输出单价 + 参考视频秒数 × 输入单价 + 超出免费额度的参考图张数 × 图片单价) × 倍率)`，官方单价在 `backend/billing.py` 的 `MINIMAX_PRICES_FEN`（2026-11-12 价格页；参考图前 5 张免费，H3-Max 前 2 张；音频免费），倍率与最低积分在后台单独设置。H3 支持 768P/2K，Highspeed/Lite/Max 支持 480P/768P；时长 4–15 秒（Max 为 5–15 秒）。内容审核类错误（1026/1027/1040/1046）不重试并退款；余额、授权类错误（1008/1004 等）暂停通道 10 分钟并通知管理员。配置 `MINIMAX_API_KEY`（或后台保存）、`DREAMINA_MINIMAX_BASE_URL`（国际站密钥改为 `https://api.minimax.io`）、`DREAMINA_MINIMAX_MAX_CONCURRENCY`。

- **方舟按条**（`ark_seedance2.0` / `_fast` / `_mini`）：调用火山方舟 Video Generation API。提交前按官方 token 公式给出整条报价：`积分 = ceil((参考视频秒数 + 输出秒数) × 宽 × 高 × 24 / 1024 × 官方单价 / 1e6 × 倍率)`，不低于最低积分。官方单价与像素表在 `backend/billing.py`（`ARK_TOKEN_PRICES_YUAN_PER_MILLION`、`ARK_OUTPUT_PIXELS`，2026-11-12 价格页），倍率、最低积分在后台「积分与充值」编辑，默认 21 积分 / 每 1 元成本。前端 `src/config/creation.js` 用同一整数算法计算，`backend/test_creation_contract.py` 跨语言校验。
  - 2.0 支持 480p/720p/1080p/4K，Fast/Mini 仅 480p/720p，时长 4–15 秒；全能参考最多 9 图 / 3 视频（总长 ≤15 秒）/ 3 音频。参考视频时长由后端解析 MP4/MOV 头得到。
  - 图片以 base64 内联提交；参考视频/音频通过 `/api/provider-media/...` 两小时签名链接提供给方舟，需要配置 `DREAMINA_PUBLIC_BASE_URL`。结果 URL 24 小时过期，任务成功后立即下载到输出目录，并把 `usage.completion_tokens` 与实际成本记在镜头上。
  - 方舟不接受含真人人脸的参考素材（`PrivacyInformation`），该错误不重试、全额退款并提示改用即梦。账户欠费/额度/授权类错误会暂停方舟通道 10 分钟并通知管理员。
  - 配置：`ARK_API_KEY`（或后台「服务配置」保存，后台优先）、`DREAMINA_ARK_MAX_CONCURRENCY`（个人账号 3，企业认证后 10）、可选 `DREAMINA_ARK_MODEL_IDS`。
- **Wan2.2 · 本地**（`local_wan2.2`，仅管理员）：管理员电脑上的 ComfyUI 通过 `tools/comfy_worker` 主动拉取任务（服务器不连入家庭网络），480p、固定 5 秒、单路排队，每条固定积分。Worker 离线时提交返回 409，长时间无进度自动失败退款。配置 `DREAMINA_COMFY_WORKER_TOKEN`，Worker 部署见 `tools/comfy_worker/README.md`；Nginx 需包含 `/api/worker/jobs/*/result` 的 110m 上传配置。

## AI 导演上下文与思考强度

### 全托管制作与验收

- 新版网页在全托管消息中发送 `qualityPolicy=director-v1`。明确要求制作时，导演自行决定景别、表演、运镜与衔接，保存导演档案和各镜必拍要求，检查分镜重复及显著的对白超时。创作预设与用户明确约束优先。没有指定分辨率且没有预算上限时优先采用模型提供的高清档。只要草稿、询价或要求等待确认时不启动付费制作。
- 新的托管视频包括单条视频、普通分镜、先补参考图再拍视频的方案。后台抽取每镜 10、16 或 24 帧，比对原图和导演档案，检查角色、画面完整性、剧情、动作、连续性和构图。画面交付线为 90 分。明显瑕疵可以否决高分镜头。打回前在疑点附近加抽 7 帧独立复核；缺少可核实的秒数、两轮证据不一致或审阅故障时等待自动复核，不能据此重拍或交付。
- 多镜作品按播放顺序用每镜四格画面联审。定位问题后只重拍该镜，再次验收并联审。人工采用的版本不会被自动替换。审阅只覆盖抽到的画面，未检测声音、口型和对白准确度；当前交付物仍为按顺序播放的分镜。
- 成功出片后质量重拍**另扣积分**，上一个版本保留，原费用不退款。新托管未限定预算或次数时，重拍持续到验收通过、用户停止或触发既有暂停条件。明确约束预算或次数的任务沿用只交付规则，只验收不追加付费重拍。质量重拍独立计数，生成失败的退款、原样重试、换轮、单次价格上限和用户停止规则保持不变。已有任务和旧客户端不会自动新增这项付费授权。
- 需要可用的 FFmpeg、FFprobe、导演图片输入与视觉模型。使用独立网关的新版全托管只通过原网关进行技术质检，无法审阅时不转交其他模型。后台保存复核进度，服务恢复后自动接续。

展开分镜可查看最新失败原因，重试成功后仍可在「查看 N 次失败原因」逐次核对即梦反馈。记录按最新尝试在前排列，提示词与重试说明可单独展开。导演卡片保留最近 50 次历史，在创作台的任务记录里打开相应文件夹可查看所有仍保存的失败记录。即梦未提供细节时不猜测原因。重新打开旧任务也会读取存档中的原始回执，无需再次生成。

AI 导演输入框可选择「正常」和「无审查」，新对话默认使用正常模型。选择随消息保存在当前会话，后台自动跟进使用同一选择。无审查模型向通过管理员确认充值或兑付套餐码的 Plus、Pro、Max 用户开放。管理员无需充值，保存网关配置后即可使用，不受「向付费用户开放」开关影响。

在「后台 → 服务配置 → AI 导演」填写无审查模型的网关 API Key，点击「读取可用模型」选择该密钥下的模型 ID。可先测试当前配置，再开启并保存。启用时验证流式工具调用。若网关不支持 Responses，系统会验证并改用 Chat Completions。密钥只可写入。

- 单镜任务失败并结算退款后，自动跟进会按本轮提示词和原参数重提，无需等待同组镜头。每次受理都可能消耗积分，仍受单次报价、余额和队列限制。
- 补参考图前，方案卡展示全部视频分镜和整案估价。可以在卡片编辑分镜，付费生成构图预览或视频候选并采用版本。确认模式在生成视频前仍需独立确认，全托管在补图完成后自动进入视频阶段。
- Web 和 Windows 桌面版从「任务记录」下载导演文件夹时，ZIP 按各方案的连播顺序编号，每镜头优先使用已采用的版本，包含单独试拍后采用的视频。下载时会重新读取其他窗口的改选。采用记录已失效时，请先在导演卡片重新选择。没有采用记录的旧任务仍可取上次成功的视频。压缩包保留分段文件，未合成单个视频。
- 新方案在保存前会校验 AI 导演创作预设。预设时长按单镜头使用，对话中明确指定的时长优先。整片时长按视频分镜合计。
- 每条导演消息最多附带 9 个素材。选中后须等所有上传完成才能发送。刷新中断时草稿保留文件名，需移除后重新添加。重复文件只向导演发送一次。
- 新任务默认逐镜核对本次选定的每张原图。可以明确指定哪些镜头分别用哪些图片，或要求先补首尾帧。新任务也可明确写「只用第二张图」或「不用参考图」。点名素材库图片可写 `使用素材库的「茶壶」`，重名时建议直接选择图片。卡片列出每镜参考图数量和待生成数量。
- 一旦方案绑定原图，追问进度、要求跟进或重试都不能让导演另建方案、改用单条任务、删图、换图或用文字重画。已提交的参考镜头只在原方案中重试。要自己改稿可在卡片编辑。另做一个独立项目时，可以新开对话，或在同一对话里以「新任务：」开头。
- 每次重试都会校验该镜原始请求，保留原图 ID、顺序、角色、人物描述、对白、剧情和生成参数。扣费前和交给生成服务前会核对图片内容。旧图没有上传校验值时，首次使用时记录当前文件的 SHA-256，供后续核对。缺图或校验不通过会阻止提交，不会降级为纯文字。实际成片的外观还原程度取决于生成模型。
- 确认模式保留原有抽帧审阅，每镜审阅重拍次数为 0 到 2，确认视频时列出额外费用上限。导演草稿及已上传附件按账号与会话保存在当前浏览器。
- 确认模式下，每个镜头或参考图原样重试最多 30 次，仍失败时主动报告并暂停。全托管下，导演方案和导演直接提交的单条生成按轮跟进。每轮首次提交后最多原样重试 30 次。导演分镜、单条生成和试拍的每次尝试只对应一个已受理任务，底层调度器可以按原编号补查。若需新建任务，必须由导演按用户授权和本轮剩余次数决定。到限仍失败，导演为失败项选择一条拍摄技术说明，启动下一轮，重试总次数不限。成功项不重复生成。鼠标悬停「全托管」可查看积分消耗及剧本呈现变化风险。
- 换轮仅更新系统在原文末尾追加的一条固定拍摄说明，不允许导演自由改稿。不支持提示词或没有空间追加时沿用原文。导演服务暂不可用时保留待处理通知，恢复后自动跟进。每次受理使用独立的尝试编号，方案卡片保留最近 50 次历史。状态持久化在 SQLite，关闭浏览器后仍继续跟进。
- 被已废弃的每日配额暂停、且开启自动跟进的已确认旧方案会自动恢复；暂停期间仍同步实际生成结果。重试次数仅在创建生成任务成功后计数，准备批次或被拒绝提交不消耗次数；准备好与已提交分别返回状态。
- 全部镜头成功后再写交付消息。余额不足、超出原报价、提交结果不明等情况暂停处理。服务明确拒绝输入、参数、参考素材或时长元数据时，导演和创作台都暂停原样自动重试。请在卡片或创作台修改后重新确认。生成结果后检失败和临时网络错误仍按既有授权处理。可在任务记录停止单镜，在方案卡片停止单个方案，或发送「停止重试」、点击「停止本对话重试」来停止当前对话的自动重试。停止状态持久化，服务器撤回尚未受理的重试并继续记录已提交的任务结果。需要手动重试时，可以在卡片点击「继续生成」。
- 创作台单条视频失败并退款后，可在结果卡片开启自动重试。每次以最近一次失败任务的实际扣分为上限。降价后再涨价、免费任务改为收费或旧记录没有明确上限时，如新报价超过可确认金额，系统先暂停。请核对当前报价再重新提交。可向导演单独发送「请停止任务 agent-… 的自动重试」或「请关闭方案 act-… 的自动跟进」，填入完整编号。明确的单项停止无需等待模型，其他任务不受影响。Android 在任务详情核对原任务及积分后开启，排队或生成期间可从「管理自动重试」进入详情停止。每次新提交都可能扣费。停止只阻止后续提交，已受理的任务仍可交付。其他窗口已停用或已产生新一轮任务时，请刷新核对后再决定是否开启。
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

- 按模型分流：Seedance 2.0 VIP、2.0 Fast VIP、2.0 Mini、2.5，以及文生图、图生图和图片放大走并发通道，不等待站内普通队列；每个任务独立查询、交付和退款。
- 一个调度器按排队顺序给各通道派发任务，每次交给空余名额最多的账号。暂时没有账号能接的任务不会挡住后面的任务。
- 并发通道限制每个账号同时在即梦官方未完成的任务数，视频和图片分别计算，默认各 10 个（`DREAMINA_VIP_ACCOUNT_CONCURRENCY`，0 为不限）。官方返回 1310 时，该账号的上限自动降到它已接受的数量；之后只要 2 分钟内没有再被拒绝，就在任务完成时放宽 1 个（每 2 分钟最多 1 次），直到回到配置值。后台「即梦账号」页显示每个账号当前的上限。
- Seedance 2.0、2.0 Fast 和智能多帧使用普通 FIFO 队列，每账号仅执行一个普通任务。一个普通任务可以与多个 VIP / 图片任务同时运行，双方不占用彼此的槽位。旧 `DREAMINA_ACCOUNT_CONCURRENCY` / 账号 `maxConcurrency` 字段仍兼容读取，但不再扩大普通模型单账号并发。
- 创作表单仅在上传/提交请求期间锁定；提交成功后即可编辑并再次生成，同参数再次点击也会创建新任务。AI 导演同样按模型分流，不会因前面的普通镜头等待而阻塞后面的 VIP / 图片镜头。
- `DREAMINA_MAX_ACTIVE_RUNS_PER_USER` 仅限制同时处理中的普通任务（含排队）；VIP / 图片任务不计入该额度。已取消站内每用户过去 24 小时的任务创建数量限制，旧 `DREAMINA_MAX_RUNS_PER_USER_PER_DAY` 环境变量不再生效；积分、全站待处理容量、账号授权与官方限流保护仍然生效。
- 队列容量按生成任务数计算；容量不足时提交接口返回 `503` 和 `Retry-After`，不会扣除积分。
- `429`、超时、连接错误及部分 `5xx` 会指数退避重试。
- 官方返回并发已满（1310）属于正常背压：该账号冷却 15 秒，不计入熔断，任务保留原排队顺序，由其他账号先接。
- 已提交到官方的任务只会交还给提交它的账号，不占用新名额，也不受提交冷却影响；它在等待恢复查询期间仍计入该账号的上限。
- 超级管理员可在后台「即梦账号」页删除账号栏位：先核对未交付和待人工核查的订单，确认已结清后停用账号，再点「删除」。停用会暂停新派单和后台查询。需要继续回收时，请在回收期限内恢复原账号的登录并重新启用。登录、执行、交付或待核对期间，系统会拒绝删除。删除会同时清除服务器上为该账号保存的官方 CLI、短剧 CLI 和旧版登录凭证，以及该账号的事件记录（服务器日志保留删除记录）。由服务器配置提供的账号（`DREAMINA_ACCOUNTS_JSON` 或默认主账号）不显示删除按钮，只能停用。
- 已提交到官方的任务只在提交它的账号上查询。查询偶发失败（超时、网络抖动、子进程启动失败）会在原账号上按 5→30 秒退避就地重试，最多 8 次，之后才交还调度器。
- 执行中的任务每 60 秒续期一次账号租约，租约有效期 180 秒（`DREAMINA_GENERATION_LEASE_HEARTBEAT_SECONDS` / `DREAMINA_GENERATION_LEASE_TTL_SECONDS`）。进程被强制结束后，遗留租约最多 3 分钟失效，任务随后继续查询原来的官方任务，不会丢失 submit id。
- 生成时发现官方 CLI 登录已失效：账号标记为「已过期」并停止派发，管理员收到通知。尚未提交的任务免费换账号重试，只有没有任何可用账号时才失败退款；已提交的任务等待该账号重新授权后继续查询，超过交付期限仍未恢复则自动退款并转入后台回收。另外每 30 分钟用 `dreamina user_credit` 检查一次所有已启用账号（`DREAMINA_ACCOUNT_HEALTH_INTERVAL_SECONDS`，0 为关闭）。
- 参考图上传阶段的瞬时失败会自动重新提交；站内排队不设超时，任务开始执行后再按生成交付期限持续查询官方结果，不会提前退款或释放普通模型槽位；并发模型不占用普通槽位。
- 只要最终结果（视频或图片）未能交付，系统自动全额退回本次积分。
- `/admin/agent/status` 返回真实的排队数、活动数、总并发和账号状态。

## 生成进度条

官方 CLI 和按条计价接口在生成期间都不返回百分比，进度条按「该模型通常要多久」模拟：开始生成时 5%，到实测耗时时约 90%，之后按指数曲线缓慢逼近 99%（慢任务也一直在动，但不会提前显示完成），交付后跳到 100%。站内排队时固定 2%；本地 Wan2.2 仍用 Worker 上报的真实进度。

- 后端 `backend/generation_timing.py` 保存实测耗时表与曲线，`sync_run_from_shots` 和 AI 导演的任务卡片都用它计算 `progress`，并在任务上返回 `expectedGenerationSeconds`。
- 创作台用 `src/utils/generationProgress.js`（同一条曲线）每 0.5 秒按 `generationStartedAt` 本地推进，服务端百分比作为下限，客户端时钟偏慢也不会倒退。两端由 `backend/test_generation_timing.py` 与 `src/utils/generationProgress.test.js` 用相同样本点校验。
- 耗时从开始生成计到结果交付（含上游排队与下载），2026-11-15 在生产环境用各模型最低档各跑一次：

| 模型 | 实测设置 | 耗时 |
| --- | --- | --- |
| Seedance 2.5 / Flash / 样片（新版通道） | 480p / 4 秒 | 187 / 136 / 193 秒 |
| Seedance 2.0 VIP / Fast VIP / Mini（新版通道） | 480p / 4 秒 | 211 / 243 / 235 秒（Fast VIP 720p / 4 秒 174 秒、480p / 12 秒 290 秒，表内 Fast VIP 取 208 秒） |
| Wan 3.0 / HappyHorse 1.1（新版通道） | 480p / 4 秒；720p / 3 秒 | 142 / 150 秒 |
| 视频超分（快速版） | 480p 4 秒 → 720p | 95 秒 |
| MiniMax H3 / Highspeed / Lite / Max | 768P / 4 秒；480P / 4 秒；480P / 4 秒；480P / 5 秒 | 109 / 47 / 30 / 16 秒 |
| Seedream 4.7 / 5.0 / 5.0 Pro / 5.5 | 1 张，2k（Pro、5.5 为 1.5k） | 约 50 / 64 / 90 / 103 秒（图生图与文生图相近） |
| 智能多帧 | 2 张图 / 2 秒 / 720p | 105 秒 |
| 图片放大 | 1 张 → 2k | 641 秒（大部分时间在上游「查询中」），表内取 600 秒 |

- 每多 1 秒时长加 2%；480p 与 720p 的差异小于单次波动，按相同处理，1080p / 2K / 4K 未实测，按 1.25 / 1.4 / 1.8 倍估算（见 `RESOLUTION_FACTORS`、`DURATION_SECONDS_PER_SECOND`）；样片转正片未实测（约 390 即梦积分一次），按 Seedance 2.5 换算到 1080p 取 280 秒。新模型没有实测值时视频按 240 秒、图片按 70 秒。上游排队变长时进度会停在 90% 以上缓慢移动，排队信息仍单独显示。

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

镜像还内置 `jimeng-novel`（即梦短剧 CLI，固定 1.0.24 并校验 sha256，安装在 `/opt/jimeng-novel`，入口 `/usr/local/bin/jimeng-novel`）。构建参数 `INSTALL_JIMENG_NOVEL_CLI=false` 可跳过；离线部署时挂载解压后的目录并把 `JIMENG_NOVEL_CLI` 指向其中的 `jimeng-novel`。升级版本需同时改 `JIMENG_NOVEL_VERSION` / `JIMENG_NOVEL_PACKAGE_URL` / `JIMENG_NOVEL_ARCHIVE` / `JIMENG_NOVEL_ARCHIVE_SHA256`。每个账号栏位在「短剧 CLI 授权」后才进入新版通道，登录同样保存在该栏位的目录里；相关环境变量：`DREAMINA_NOVEL_ACCOUNT_CONCURRENCY`（默认 3）、`DREAMINA_NOVEL_LOGIN_TIMEOUT_SECONDS`（默认 600）。

`DREAMINA_ACCOUNTS_JSON` 仍作为旧部署的启动配置兼容入口。启动时其中的账号会自动登记到后台账号池，之后可以直接在后台启用、停用或重新登录。

每个账号的登录目录和令牌文件必须独立，账号 ID 也不能与其他通道的调度 ID 冲突。登录目录或令牌文件重合、未结订单的登录目录被改动时，后端会停止启动。先恢复原配置并核对历史订单，避免把新凭据用于旧回执。服务端进程的公共目录不代表账号曾经使用的登录身份，升级注意事项见[发布演练与回退手册](docs/release-rehearsal-2026-12-29.md)。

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
DREAMINA_CORS_ORIGINS=https://dreamer3.com,https://www.dreamer3.com
```

`DREAMINA_AUTH_TOKEN_TTL_SECONDS` 控制登录 token 有效期，`DREAMINA_LOGIN_RATE_LIMIT_WINDOW_SECONDS` 和 `DREAMINA_LOGIN_RATE_LIMIT_MAX_ATTEMPTS` 控制登录失败限流。

生产环境默认关闭公开注册（`DREAMINA_ALLOW_PUBLIC_REGISTRATION=false`），并限制单用户上传总量和普通模型同时生成数，不限制每日任务创建数量。开放注册前应配置验证码或邀请机制，并根据业务容量调整 `.env` 中的配额。

### 链动小铺兑换码充值

1. 发布新后端和前端。套餐实售价以站内「积分与充值 → 充值套餐」为准，并在链动小铺对应商品里核对到账积分和售价。
2. 超级管理员在「积分与充值 → 兑换码」生成一批常规套餐的码并下载 TXT。在链动小铺对应商品点击「加卡 → TXT导入」，每行一枚，付款后每份发一枚。TXT 含可兑换的明文，请只用于导入对应店铺库存。
3. 在后端 `.env` 设置 `DREAMINA_ENABLE_REDEEM_RECHARGE=true` 以启用站内的「去购买」和兑换入口（未设置或为 `false` 时积分页不显示购买入口）。把已上架并有库存的商品加入 `DREAMINA_LDXP_PRODUCTS`，格式与示例见 `backend/.env.example`。站内只有在套餐积分和售价与配置相同的情况下才显示购买链接。修改商品时请同步更新两边的价格与配置。
4. 用小额套餐验证付款出码、登录兑换和再次提交只到账一次。临时停卖时同时在链动小铺下架商品并关闭站内购买入口，已售出的兑换码仍可在积分页使用。退款前在小铺核对订单，再到站内查码；未兑换的码可作废，已兑换的退款按售后规则处理。

Light（`starter_50`）为 50 积分常规档，可重复购买。旧首充名额已停止发放，已发放的首充兑换码仍仅限原绑定账号使用。

若有已领取并仍可用的旧首充名额，持有人可在积分页查看原购买口令。前端构建变量 `VITE_LDXP_FIRST_TRIAL_GATE_URL` 仅用于该旧名额的口令页入口。

参考素材配额（`DREAMINA_MAX_UPLOADS_PER_USER`，默认 80，需高于单任务最大素材数：HappyWan 全能参考 70 个）只统计还没用到任何任务或未结束 AI 导演方案里的普通上传（草稿）。已被任务使用的素材和 AI 导演生成后转成的参考图不占这个名额，只计入账号总空间（`DREAMINA_MAX_UPLOAD_TOTAL_BYTES_PER_USER`，默认 500 MB），删除历史任务即可回收。同一用户再次上传内容完全相同的文件会直接复用已有那份，并刷新它的上传时间。系统会自动清理孤儿素材：未被任何任务引用且超过宽限期（`DREAMINA_REFERENCE_CLEANUP_GRACE_SECONDS`，默认 24 小时，用于保护尚未提交的草稿素材）的上传会被定期清扫（`DREAMINA_REFERENCE_CLEANUP_INTERVAL_SECONDS`，默认 12 小时）；上传触顶时也会先为该用户即时清理一次再判定，这次清理中已结束或被替换的方案生成、且没有任务在用的参考图不受宽限期保护。删除历史任务会立即回收其专属素材。官方即梦平台不存在账号级素材数量限制，此配额纯属站内存储保护。

AI 导演每个用户只保留最近 20 个对话（`DREAMINA_STUDIO_AGENT_MAX_CONVERSATIONS`，按最后活动时间）。新建对话时和后端启动时会删除更早的对话；正在回复、AI 导演正在跟进或方案仍在提交镜头的对话会先跳过，空闲后再删。删除对话会停止其方案的自动跟进，并关闭只能在该对话里确认的待确认方案；已生成的任务仍留在历史记录里。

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

`dreamina_studio_tls.conf` 是 `dreamer3.com` 已签发 Certbot 证书后的生产模板。安装前必须确认其中证书路径真实存在，并始终先执行 `nginx -t`；首次签发证书前继续使用 HTTP 模板。

如果前面还有代理，应只对该代理的固定 CIDR 配置 Nginx `set_real_ip_from`、`real_ip_header X-Forwarded-For` 和 `real_ip_recursive on`。当前反向代理会用解析后的 `$remote_addr` 覆盖发往应用的 `X-Forwarded-For`，不会把客户端伪造的链继续传给后端。不要在没有访问控制的公网源站上盲目信任任意转发头。

## 代码结构

后端按领域分层（`backend/`），`main.py` 只是组合根：

- `app_config.py`：环境变量、路径与 StateStore 单例
- `schemas.py`：全部 Pydantic 模型
- `runtime_state.py`：进程内缓存与协调原语（SQLite 仍是持久化事实源）
- `auth.py` / `deps.py`：密码哈希、令牌（含 tokenVersion 吊销位）、限流、签名 URL 与鉴权依赖
- `billing_service.py` / `settings_service.py` / `notification_service.py` / `agent_service.py`：业务服务层
- `routes/{auth,billing,admin,agent,ops}_routes.py`：按域分组的 APIRouter
- `local_agent.py`：AI 导演本机模型的配对与消息转发
- `novel_model_catalog.py`：检测官方新模型，并在运行中添加到站内
- `provider_health.py`：通道欠费或失效时锁定模型，区分用户提示与管理员原因
- `novel_catalog_check.py`：命令行工具，核对即梦短剧 CLI 的官方模型参数与报价
- `novel_provider.py`：即梦新版通道（jimeng-novel CLI 的登录探测、节点提交 / 查询 / 恢复、样片转正片、视频超分）
- `follow_up_service.py`：历史任务的后续服务（样片转正片、视频超分）的校验、报价与入队
- `metrics.py`：Prometheus 文本格式指标（`GET /metrics`，需管理员令牌）
- `event_bus.py`：进程内发布/订阅总线，驱动 `/notifications/stream` 与 `/agent/events` 两条 SSE

前端入口 `src/App.jsx` 是轻量壳（React.lazy + Suspense 按路由分包）：

- `src/pages/{AuthPage,AdminPage,WorkspacePage}.jsx`：各页面组件
- `src/utils/{appConstants,queueFormat}.js`：共享常量与格式化函数（`routes/formatters/session` 已迁移为 TypeScript，`npm run typecheck` 严格检查）
- `src/components/`：跨页面复用组件

## 界面动效

动效语言是「镜头感」：生成结果像镜头对焦一样由模糊变清晰，页面之间柔切，抽屉和底部弹层沿用侧栏的减速曲线。

- 时长、缓动、位移等 token 和共用关键帧在 `src/styles/motion.css`。进入用 `--studio-ease-out`，离开用 `--studio-ease-in`，离开时长约为进入的三分之二。只给 transform、opacity、filter、clip-path 做动画。
- `html[data-motion]` 决定完整动效还是减弱动效，由 `src/utils/motionPreference.js` 根据系统设置和「个人中心 → 界面动效」写入。样式和脚本都读这个属性，不直接读 `prefers-reduced-motion`。减弱模式下位移 token 归零，位移、循环动画和过渡停止，带 `.motion-fade` 的元素只保留简短淡入淡出。
- `src/utils/motion.js` 负责发起 View Transition（换页柔切、结果图放大、主题圆形扩散），浏览器不支持或用户选择减弱动效时直接切换。
- 退场动画用 `usePresence`（元素在 `data-state="closing"` 的动画播完后才卸载）。滑动指示条用 `useSlidingIndicator`，列表重排用 `useFlip`，数字滚动用 `useCountUp` / `CountUpNumber`。
- Playwright 默认以减弱动效运行，保证结果稳定。专门检查动效的用例（`motion` 分组等）会切回完整动效。

## 开发引导与验证

第三阶段新增本机草稿恢复、类型化工作台 hooks、后端生成的能力契约、导演消息分页与媒体缓存优化，详见 [第三阶段优化说明](docs/phase3-optimization.md)。SQLite schema 升至 12，按“后端迁移 → 前端发布”顺序上线；新增 npm run test:browser 与 npm run contract:check 验证入口，VIP／图片生成并发保持原样。

第二阶段历史分组分页、批量查询、异步持久化及监控指标说明见 [第二阶段优化说明](docs/phase2-optimization.md)。SQLite schema 升至 11；先部署后端完成历史索引回填，再发布前端。任务与计费机制保持兼容，VIP／图片生成并发不变。

第一阶段余额与上传修复的配置、增量迁移、接口兼容和发布顺序见 [部署说明](docs/phase1-deployment.md)。上传默认上限：图片 10 MiB、视频 200 MiB、音频 30 MiB，每用户合计 500 MiB；已有显式环境配置继续生效。资料更新使用事务内字段更新，素材配额由 SQLite 原子核验，上传支持可选幂等键。浏览器页面的文件传输并发为 2，VIP／图片生成并发行为保持不变。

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

- 用 `scripts/backup_database.py` 在线备份 SQLite。每个数据库使用独立的备份目录，默认写入 `backend/backups/`，`--keep N` 至少保留 1 份，默认 7 份。脚本先校验新副本，再轮换旧备份。不要将手工快照和运行库放入备份目录。发布前另做[恢复演练](docs/release-rehearsal-2026-12-29.md)。
- 设置 `DREAMINA_LOG_FORMAT=json` 可将后端日志切换为单行 JSON，便于日志采集。
- `GET /metrics`（管理员鉴权）输出 Prometheus 指标：调度器队列/重试计数、账号容量、按状态统计的任务数、用户数与进程运行时长。
- 会话吊销：`POST /auth/revoke-sessions`（本人换发新令牌）与 `POST /admin/users/{id}/revoke-sessions`（管理员强制下线）。
- `GET /agent/events`（用户鉴权）推送任务状态更新；`GET /notifications/stream` 改为事件总线驱动，不再逐连接轮询数据库。

## 验证（CI 等价命令）

开发机已登录即梦或保存过服务配置时，可先在已安装后端依赖的虚拟环境里运行 `python scripts/run_isolated_backend.py`。它使用临时应用和用户目录，清理测试子进程里的通道配置，阻止 Python 直接访问外网或启动真实生成 CLI。也可以追加单个 unittest 模块名。该入口用于可信的本仓测试，不能隔离任意原生子进程。发布前检查和回退见[演练手册](docs/release-rehearsal-2026-12-29.md)。

```powershell
python -m unittest discover -s backend -p 'test_*.py' -v
npm run lint
npm test
npm run build
Set-Location backend
docker compose config --quiet
```
