# 梦之镜工程验收记录

本轮从本地 `main` 的 `d8fd54a51d04fd46f5f7dc7f662d0f6dbad02adf` 开始。候选改动在 `qa/1229-review`，没有推送、部署、签发生产版本、联系真实用户或发起付费生成。发布操作和回滚前提见[发布演练与回退手册](release-rehearsal-2026-12-29.md)。

## 结论

建议先做受控内测。新订单、已扣费但结果未知的订单、已交付和已退款的订单必须能从持久化记录分开判断。重启和用户点击重试都不能代替新的付费授权。上线前先清点未决订单并验证备份，再分别验证实际厂商的回执格式和正式客户端。

本轮使用多个隔离 Git 工作树。导演、计费、客户端由不同实现者提交，我负责后端认证、数据边界、集成和复查。基线目录 `C:\code\DreaminaStudio` 原有 `android-native/README.md` 修改，另有 `CLAUDE.md`、`docs/高校AI创作教育合作试点简报.docx`、`src/assets/plan-film.svg` 未跟踪。这些内容不包含在候选提交中。测试目录位于 `C:\code\ds-qa-1229`，原始日志在该目录的 `logs` 子目录，均不属于发行包。

## 已修复的高风险问题

功能候选为 `a7dd540`，从基线算起共 295 次提交，其中 64 次合并。按 Git 统计，277 个文件增加 34,431 行、删除 3,990 行。按测试目录、测试文件名、验证脚本和基准脚本粗分，118 个文本文件增加 22,629 行，另有两段纯色 WebM 测试素材。交付文档的后续提交另计。大范围调整集中在任务执行、导演状态和 SQLite 写入，建议逐模块审阅。

下表按后果排序。提交号是可单独审查的入口，相关联的提交需要一并审阅。复现使用一次性 SQLite、合成用户、合成媒体和受控的服务响应。表中涉及金额的数字均为测试积分。

| 严重度 | 复现与影响 | 根因与改动 | 复验入口 |
| --- | --- | --- | --- |
| 严重 | 原单 70 分，第一次重试实际降至 10 分。用户停止再按 10 分重新开启，价格回到 40 分仍会扣款。0 分也曾被当作无上限 | 重新授权时覆盖旧上限。每次重试取已授权上限和上一单实际扣分的较小值。无上限记录不允许新增付费。扣费事务重查等待期和上限。Web 及 Android 显示本次上限。`1545258`、`c67ead9` | `test_billing_recovery`。真实 API 经过调度器两次派发都失败，均收到模拟回执并退款。重启后原来为 3 单余额 960，现在为 2 单余额 1000。0 分涨到 70 分原为 2 单余额 930，现为 1 单余额 1000。浏览器核对 70 → 10 → 0 的提示，375 × 740 时按钮和价格同时可见 |
| 严重 | 两个本地 CLI 账号重启后调换顺序，A 的回执可能在错误的配置目录下补查。Windows 短剧 CLI 的同一份系统登录还可能被多个账号占用 | 调度器使用初始化后的账号配置，重查先核对原账号与启用状态。Windows 系统登录保留单一归属，归属不明时先暂停。已停用、有租约、保留未知回执的账号受删除保护。管理操作在写入时复验权限。`6f307c7`、`bfbe82d`、`18f8b51`、`9edced4` | `check_generation_restart.py accounts`，5 次模拟子进程调用，6 个配置路径共 30 项，原先错 26 项，修复后错 0 项。原先多账号共用短剧登录会受理并扣分，修复后返回 503、无扣分。指定唯一归属后同键两次只扣一次。凭据存储为替身 |
| 严重 | 明确只许生成一次，平台退回结果后调度器仍会再次提交，导演与调度器各自计数。参数无效也会跨轮次持续提交 | 导演管理的尝试只能产生一份已受理订单。允许原编号补查和未受理时等待。明确拒绝输入、参考图、时长或参数时暂停，编辑后按新版本重新确认。`623768b`、`ec80911`、`a45fb78` | `check_director_restart.py --once`、`--invalid`，曾发生第二次受理，修复后均为一次受理、一扣一退。模拟 Ark、MiniMax 和泽西的不可恢复错误，重启和重复扫描后从 3 次 POST 降为 1 次 |
| 严重 | 关闭重试后，早先的开启请求迟到，或连接在服务端查任务时取消。原先可能新建一单并多扣 70 分。重复开启还可清掉等待期 | 导演按方案时间校验，创作台使用持久化开关版本。重复开启不重置通道等待时间。停止通过查证、更新直至提交，调用方中途取消仍可落库。进度消息保留停止入口，其他窗口重新读取新状态。`eb163be`、`afbd159`、`6b36dae`、`cbf76ca` | `test_billing_recovery`、`test_state_store`、`test_studio_followup` 与三端操作。创作台与导演文字停止两条路径各注入两次取消，再调用调度器，均从 2 单、余额 930 修正为 1 单、余额 1000。三次同版开启加两次并发派发只新增一单 |
| 严重 | 新下载的 MP4 暂时不可读，旧逻辑误当作无需摘要的老记录。恢复时可能发布同路径的替代文件 | 单独标注尚未核验的媒体，在全新私有目录按原回执查询，无可验证回执则保留待处理。未校验之前不交付、不追加扣款。`6026890` | `test_worker_settlement`、`test_billing_recovery`、`check_generation_restart.py unverified`，恢复时 1 次提交、2 次同号查询、只扣 10、无剩余租约 |
| 严重 | 同秒备份会被覆盖。保留数为 1 时，空库可淘汰唯一有效备份，若把按时间命名的运行库和备份放在同一目录，还会误清运行库 | 备份源使用只读事务。临时副本先做 SQLite 快速检查，再用独占文件名发布。目录级操作系统锁互斥，轮换跳过源文件、非标准文件名、链接和带事务日志的副本。建议每个库用独立目录。`3e35d3e` | `test_online_backup`、`test_release_snapshot`。7 种初始失败。真实命令在线备份时第二笔扣款未提交，备份余额 90，写事务提交后测试源库余额 80 |
| 严重 | 指令提交已受理，进程超时、管道断开或取消。重启可能再次提交或把另一任务的结果交给用户 | 在调用前写入提交状态，保留独立输出流中的已受理编号。完整解析回执的任务、线程和状态，冲突或截断时拒绝据此完成或退款。`a8f3475`、`8f69387`、`e01c1c0`、`e7ae04c` | `test_jimeng_cli`、`test_novel_provider`、`test_cli_json`，另有合成子进程、断管和取消实验 |
| 严重 | 已受理的 HTTP 订单遇到 5xx、轮换凭据、重复 JSON 字段或暂时没有媒体链接。曾出现错单和误退款 | 首次提交后按原编号查询，私有凭据指纹不符时暂停。Ark、MiniMax、泽西禁用含冲突字段的回执。`f2ce290`、`94212b2`、`709e628`、`1f1650d` | `test_provider_submission`、`test_zexi_provider`、`test_zexi_integration`。模拟提交重复编号只发 1 次 POST，查询冲突后仍查原号 |
| 严重 | 票据丢失后连续提交，删除或批量删除后旧请求抵达。原先可重复出单、看见已删除任务，或在账号停用后无法找回已付任务 | 每个用户与幂等键共同确定订单。删除时保留作废摘要，旧键返回 409 和 `X-Dreamina-Retired-Key: 1`。新订单才做准入和报价，恢复前按任务锁重读。`27130c8`、`6aa6cbe`、`00d2dd3` | `test_billing_recovery`、`test_retired_conversations`、`check_billing_delete_races.py`。迟到重放、详情和再次重放的响应由 200/200/200 变为 409/404/409 |
| 严重 | 取消、退款、过期和队列分派相撞，或账本已经缺失、金额不同。旧系统可能重复退款、继续执行已取消任务 | 保留任务槽位至数据库提交，失败回滚队列和账本。退款前核对原用户、原单和真实扣款。无回执的未决扣款只能在确认未交付后由超级管理员按版本核对处理。`d74a245`、`a84dbb0`、`f7f87e1`、`8365f4b` | `test_billing_recovery`、`test_generation_scheduler`、`test_account_pool_resilience`，管理端核查与授权回归 |
| 严重 | 两台设备改同价分镜，旧确认迟到。问句、引用或带预算上限的请求也可能触发多次自动付费 | 使用会话、当前消息、素材顺序、确认版本、所选镜头和价格上限校验。停止指令与重试在扣款前再次检查。`110b961`、`dfceb6c`、`da8d01e`、`5b04793`、`2196b37`、`ee8f68c` | `test_director_paid_intent`、`test_studio_admission`、`test_studio_retry_limit`、`test_studio_followup`。一次授权上限 10 的失败场景由 3 扣 2 退变为 1 扣 1 退 |
| 严重 | 生成完成、媒体落盘、通知和数据库提交之间中断，或已复核视频被同大小文件替换。曾出现错误交付、提前展示、付费重拍或误退 | 结果暂存和最终发布分开，未提交前隐藏媒体地址，重新核对本地内容摘要。Worker 领取与成功回写有条件限制，上传检查 MP4 容器结构、记录内容摘要。`cc30c36`、`0ae00f5`、`580ad3b`、`8ab181c`、`4015db6` | `test_director_delivery_races`、`test_worker_settlement`、`test_provider_media_atomic`，同长度视频替换、断盘恢复和 FFmpeg 真视频对照 |
| 高 | 旧派发尚未结束，另一窗口停止后重新开启。旧请求会立刻扣费、错误停止新授权或加上一小时的等待。损坏的旧任务会中断其他用户的整批扫描 | 任务编号和开关版本共同约束扣费、退避和结束。只有生效的写入才发送通知。单条不可读记录单独暂停，保留记录和错误编号。`564c8b9` | `test_billing_recovery` 复现三种旧结果，旧派发均不改变新授权，下轮只新增一单。另一个场景注入三份不同的错误文档，全部暂停且日志不含提示词，另一位用户仅扣 70 分。范围为运行中创作台重试扫描，不能替代损坏数据库的离线恢复 |
| 高 | 导演正在生成回复时，指名停止可能收到 409。工具参数与用户指定目标不一致时会误停其他任务，否定句也可能被理解成停止 | 完整编号的停止指令按当前用户、方案所属会话和任务类型处理，绕开模型排队。普通对话中的工具参数再核对指定目标，否定“停止”不改变原设置。`25e0006` | `test_director_task_targets`。同时启用两个已退款视频，指名停止第一项后仅第二项产生新订单。跨账号与跨会话拒绝，不能把单项停止扩大至整个对话 |
| 高 | 离线快照有取消未退订单、待补查镜头或尚未释放的租约，`--require-drained` 都误报可以切换 | 单独清点取消扣款、已退款待查结果和全部租约。按外部结果状态识别已过期和已完成的补查。`a7dd540` | `test_release_snapshot`。三类反例的退出码均从 0 变为 2，退款、补查和释放后回到 0。每次比较快照原始字节 |
| 高 | 队列前面有大量暂停方案时，刚获确认的分镜需要等几秒才获调度。停止整个对话也曾因单个损坏方案而中断 | 优先调度已确认可运行方案，同轮复用只读连接，保留后续扫描与异常隔离。停止按批处理，无法读取的项目明确返回并保留核查入口。`848a90f`、`eb163be` | `test_studio_actions`、`test_studio_followup`、`benchmark_plan_sweep.py`。下表给出可复现等待时间、写入和连接数量 |
| 高 | 导演交付选中首版，任务历史却打包了最近一次成功的重拍版，独立试拍可能漏掉 | 下载时从一个会话详情响应中读取最新的已采用版本及顺序。试拍核对所有者、方案、镜头和试拍编号。需要重选时先提示对应镜头，阻止无声替换。`a874bb9`、`5177329` | 浏览器保存并解开 ZIP。桌面代理双窗口对照旧包失败，新包先播放绿色重拍版，另一窗口改选蓝色首版后归档正确。保留尝试记录 |
| 高 | 三类 CLI 已受理的订单可能把缺尾、无视频轨或不完整的 MP4 标为成功 | 检查容器、视频轨、媒体区段与长度，已有回执继续按原号核对。`592b387`、`9d5a0ab`、`bca859d` | 本地模拟子进程用 877 字节残片复现，即梦、短剧、超分分别只有一次 -70、-30、-10。恢复后均取回完整 878 字节样片。无摘要的旧记录同样验证文件，重启只用原账号查询原回执。未对 URL 指向的远程文件做真实性承诺 |
| 高 | 一个方案的账本查询暂时不可用、事件损坏或正在编辑，会阻塞其他方案。重启时丢失回执的任务还会占住普通账号 | 不把短时数据库故障算作终态。扫描分离异常方案，将数据库查询移出事件循环。未知订单进入人工核对时原子释放对应租约。`b9ff39d`、`2b9cc4a`、`c39ea8f`、`d45fd93` | `test_studio_actions`、`test_studio_followup`、`check_generation_restart.py`。复现时使用 30 秒租约，后续普通任务等待由 30.56 秒降至 0.49 秒 |
| 高 | 旧会话在验证码、密码、权限或资料变更后继续写入，过期授权仍可改变管理数据或排队的本机代理调用 | 在事务中重验当前会话与权限，SSE 重连刷新余额，绑定设备、账号、实例、配对和回复。Agent Bridge 1.1.3 在运行中拒绝换绑。`858146c`、`bb6e0dc`、`6e6c90c`、`f59cbd9`、`a1b1adb`、`a687d6f` | `test_token_revocation`、`test_local_agent`、`tools/agent_bridge/bridge.test.js`，两个独立进程模拟追加浏览器、切站点与撤销 |
| 高 | 部分上传失败、删图或重排后“图 2”可能指向别的文件。清理与提交同时发生，旧文件也可能复用 | 保留显式角色与顺序，无法消歧时要求用户确认。按文件与事务内的归属和绑定复核，清理先分批解除未引用记录。`36b8900`、`1b2a9f6`、`2e4ef52`、`f313736`、`cbbfad9`、`f214c10` | `test_upload_atomic`、`test_director_attachment_chain`、`test_agent_flow`。核对实际分派的素材、文件顺序和提示词 |
| 高 | 重度创作者从旧历史发起超分，原片仍在却显示已清理。另有原片被替换或临时副本只写入部分字节的情况 | 缓存未命中时按源任务归属读取原镜头。核对原片摘要，派发使用已验证的私有副本，发现短读、短写即停止。`cc49541`、`6b408cd`、`66e192b` | `test_follow_up_integrity`、`test_upload_atomic`。覆盖报价前淘汰和扣费后执行前淘汰 |
| 高 | 重连、切号、改站点、延迟 401、手机切后台或第二标签页回复可能覆盖新草稿、重新付费或发错凭据 | 按服务器、前缀、用户隔离客户端凭据和待确认记录。Android 未明确同意时要求确认。新标签页的文字和删除操作优先于旧页面异步回包。`594e723`、`3223b39`、`3f4da32`、`08336a2`、`6033e21`、`76e1594` | `tests/browser/workspace.spec.ts`、Android 的 `RunsRepositoryTest` 与导演、网络、资料单元测试 |
| 高 | Web、Android 或 Windows 把 206、带分段头的 200、错误页或空响应当成已下载成片。Windows 两站同版本更新互相覆盖 | 验证响应和字节，取消与失败清理临时文件。Windows 按站点和 API 前缀隔离 OTA，保留已确认回退包，切站后丢弃旧页面读取。`23bd670`、`f0497af`、`d78887e`、`1b02f18` | `tests/desktop/test_ota_scope.py`、`test_loopback_proxy.py`、`webview_e2e.py`、Android OkHttp 本地回放 |
| 高 | 较慢的客户端会漏掉余额、任务删除和完成事件。服务器的待执行唤醒回调还能积压大量内存 | 发布时就限制队列长度，同一任务仅保留最新的待发状态。遇到缺口先排空连续记录，再让客户端重连。非零游标按时间和编号分批补读。Android 在通道有空间时才推进游标，任务与通知流错过三次心跳后重连。Web 在清理轮询前判断事件版本。`e96e57f`、`985fcef`、`8526b50`、`4f71a3d`、`838251c` | `test_event_bus`、`NotificationStreamClientTest`、`RunsRepositoryTest`、`network_e2e.py`。真实 Kotlin 网络层第一次只收到 356/380 条，漏掉第 257 至 280 条。修复后两次连接按序收到 380 条。浏览器补测同批旧进度和同一时间戳的排队消息 |
| 中 | 通知开关跨设备互相覆盖，个人设置写入时撤销会话，签名地址出现在 HTTP 日志 | 仅发送实际编辑的字段，服务端按最新值合并。只在服务端声明能力时启用通知子项差量。HTTPX 和 Uvicorn 隐藏敏感查询值。`50ee221`、`a687d6f`、`f99a690`、`dc93742`、`1f4f41b` | `test_account_service`、`test_studio_director_autonomy`、`test_access_log_privacy`、`ProfileSettingsTest` |

## 独立复查后再次修复的问题

- 收紧个人设置会话校验时，AI 导演工具仍传旧的用户编号。749 项组合测试暴露了这一项错误。`a687d6f` 修正调用并将通知写入纳入同一授权规则，195 项相关回归通过。
- 第一版 Windows 站点隔离仍能在元数据写入失败时破坏旧目录，或覆盖试运行中的回退包。两项独立复现先失败，返工后通过，另有 14 项永久 OTA 测试。
- 一次回执恢复查询完成后，另一设备已经删除了订单。旧逻辑会把删除前的快照重新填入缓存。另两项覆盖读镜头中断和容量上限。`66e192b` 三项均失败，`00d2dd3` 三项均通过。
- 调价回归从手工写入失败记录改成由 HTTP 提交、调度器分派、模拟上游两次失败、写入相应退款。再次放回未修复的 `cbf76ca` 对照，4 项测试的 6 个断言失败，合并修正后 285 项相关组合测试通过。第二轮又核对了停用和重新启用之间的旧响应。
- 保留显式付费上限的请求与用户明确开启的持续全托管语义不同。前者不会按默认规则追加付费重试。无限额模式仍按项目现有规则分轮处理，上一轮用尽后的下一轮可能继续扣费。


## 关键测量

同一台 Windows 电脑，Python 3.11.5、SQLite 3.42.0。历史、查账和调度的基线均为 `d8fd54a`，分别对照 `f0497af`、`8e31e26`。表中成对数字来自先旧、再新、再新、再旧的两次独立运行。历史时间为每次 9 个样本的中位数。调度使用不做实际生成的本地执行器。内存为 `tracemalloc` 跟踪的 Python 分配，未包含浏览器、SQLite 原生缓冲、模型或 FFmpeg 子进程的常驻内存。

| 场景 | 基线 | 候选 | 解释 |
| --- | --- | --- | --- |
| 删除 100 笔，每笔 4 次并发重放 | 79 笔重复扣款，余额 7,470 | 0 笔重复扣款，余额 13,000 | 初始 20,000，每单 70。竞争顺序导致基线次数波动，两个库的完整性检查均通过 |
| 15,000 条历史，普通分页 | 141.19 / 140.99 ms | 57.17 / 57.57 ms | 每页 4 次查询降至 2 次 |
| 同库搜索 | 182.46 / 181.93 ms | 68.95 / 68.67 ms | 排名、总数、封面和分页共用结果 |
| 清理 550 个未引用文件，共 2,252,800 字节 | 1,789 / 1,817 ms | 295 / 287 ms | 连接 552 → 1，写语句 550 → 2。两次都实际移除 550 个测试文件 |
| 冷启动筛查 5,000 单，5 笔待处理 | 61.53 ms，5,001 次查询 | 16.69 ms，1 次查询 | 9 轮中位，Python 峰值 36.9 → 14.4 KiB |
| 4 个执行槽、996 个等待项，带内存跟踪 | 1,512 / 1,498 ms | 76.9 / 80.1 ms | 峰值 709.3 → 706.5 KiB。查队尾位置约 1.3 ms，变化很小 |
| 500 / 1,000 / 3,000 个空任务，不开跟踪 | 53.6 / 199.8 / 1,752.5 ms | 10.2 / 26.3 / 152.8 ms | 各跑 3 轮取排空耗时中位。3,000 项跟踪峰值 2,153.1 → 2,176.5 KiB |
| 1,000 笔待查，50 轮每轮限 20 | 只查到 20 笔，1,000 次持久化调用 | 覆盖 1,000 笔，0 次无变化写入 | 模拟状态不变。每轮中位 0.77 → 1.42 ms，额外峰值 8.7 → 140.6 KiB。公平轮转有内存成本，重启后轮转顺序重新建立 |
| 64 MiB 原片，记录并校验内容，7 次热读 | 初版摘要核验 99.0 ms，峰值 2,077 KiB | 单缓冲核验 72.3 ms，峰值 1,054 KiB | 对比 `6b408cd` 前后。只核对路径约 1.3 ms。额外读取换来同名同长度替换检测，超分临时副本占 64 MiB，用完剩余 0 个文件 |
| 事件循环暂停时，一个工作线程连续发送 50,000 条消息，正文各 1,024 字节 | 暂存 50,000 条，分配峰值 72,851 KiB | 接收 256 条，峰值 330 KiB | `e96e57f`。单订阅者，抑制日志。20,000 条时为 29,045 → 330 KiB。这里测量的是主动制造积压后的内存上限，未测试网络带宽 |
| 10 万个不同的导演和缩略图锁键释放后 | 10 万把锁仍被持有，23,142 KiB | 剩余 0 把，0.31 KiB | `961232e`。带跟踪的遍历中位 656.1 → 864.4 ms，约增加 2.1 微秒每个键。并发访问同一文件只编码一次 |
| 250 个暂停方案，3 轮扫描 | 1,251 个连接，约 3.2 秒 | 251 个连接，约 0.6 秒 | 最大心跳间隔从 3,170 / 3,225 ms 降到 3.13 / 6.89 ms。两边都没有写入 |
| 1,000 个暂停方案，3 轮扫描 | 5,001 个连接和查询，12.87 / 12.84 秒 | 1,001 个连接，3,001 次查询，3.73 / 3.83 秒 | `c39ea8f`。最大心跳间隔 12,873 / 12,843 ms → 12.66 / 9.42 ms。扫描总耗时仍随队列增长 |
| 1,000 个暂停方案外再加一个刚获确认的方案 | 排队入口等待 3,449.76 / 3,437.03 ms | 5.85 / 6.02 ms | `ec80911` 对照 `848a90f`。探针在队列入口固定返回 503，没有真正提交。完整扫描 3,449.80 / 3,437.08 → 584.80 / 550.67 ms。两边均查 3,004 次、零写入，连接 1,002 → 2，5 ms 心跳最大间隔 14.76 / 15.63 → 5.58 / 5.83 ms |
| 一次停止 250 个已暂停方案，阻止迟到的开启 | 299.85 / 299.21 ms，旧版本全部仍有效 | 25.98 / 15.78 ms，250 个旧版本全部失效 | `a45fb78` 对照 `eb163be`。均查 251 次，连接 251 → 3，写入 0 → 250，最长心跳间隔约 299 → 10.96 / 8.32 ms。这里包含将停止持久化的新操作 |
| 48 个已采用试拍，同账号另有 15,000 个无关订单 | 首版新增 SQL 中位 52.106 ms | 按选中编号查主键，中位 0.095 ms | 新增功能迭代期间的两种查询顺序，7 次热读。1 个和 48 个已选试拍均为 2 个连接、5 次 SELECT。永久测试按虚拟机指令数限制遍历 |

### 实际提交接口与排队

通过本地 ASGI 访问带身份的 `POST /agent/runs`，执行器返回合成回执与逐单带标记的可播放 MP4。每个场景都重新创建数据库。小场景按旧、新、新、旧的次序重复两轮，共每版 4 次。下列数值是每轮汇总再取中位数。新版本使用 `29e1937`，基线使用 `d8fd54a`。

- 12 位创作者、12 并发、3 个执行槽。180 次请求形成 36 笔订单，最多等待 33 笔，取消 9 笔，27 笔进入执行，净扣 270，余额合计 11,730。
- 提交请求的 P95 中位数从 228.0 ms 到 213.2 ms。基线范围 210.6–270.0 ms，候选范围 179.5–281.0 ms，样本不足以声称高分位延迟稳定改善。重启重放 P95 从 83.42 降至 50.11 ms。
- 接收整批请求耗时 2,188.8 → 1,631.5 ms，取消 194.0 → 124.8 ms，排空队列 1,322.2 → 1,475.8 ms，重载和重放 194.7 → 107.8 ms。排空阶段慢约 12%，需要继续观察账本与媒体校验的成本。另开跟踪时 SQLite 连接 1,254 → 925，查询 2,191 → 2,101，插入 621 → 684，Python 峰值 3,692.6 → 3,571.6 KiB。
- 80 位创作者、24 并发、4 个执行槽。720 次请求形成 240 笔订单，最多等待 236 笔，取消 59 笔，181 笔进入执行，净扣 1,810，余额合计 78,190。重启时三类缓存分别为 200 项。原版全量重放后各涨到 240 项，候选仍各为 200 项。两个库的完整性检查均通过。该场景每版只跑一次，整批接收 11.27 → 7.68 秒，排空 8.44 → 8.70 秒，重载和重放 1.27 → 0.84 秒。

各次运行结果以实际工作量解释。临时文件、Windows 缓存状态和后台任务都会影响耗时。上述排空时间没有计入任何外部生成、排队或影片编码时间。

### 额外写入和原账号查证的成本

又用同样的 12 位用户场景对照 `d8fd54a` 与 `6026890`，开启 `--operations` 分项计时，仍然是每版四次。每轮都是 180 个请求、36 单、9 次取消、27 次模拟生成、净扣 270。提交 P95 的四次中位数为 207.38 → 189.41 ms，恢复重放为 92.56 → 52.34 ms。整批接收为 1,888.95 → 1,589.85 ms，取消为 181.85 → 114.05 ms。

排空阶段从 1,186.35 增至 1,386.30 ms，约慢 17%。持久化调用从 102 增至 126 次，SQLite 写事务从 177 增至 201 次。增加的 24 次与排空阶段开始后才启动的 24 个任务对应。新版本在提交前留下可恢复标记。累计写锁等待约 500.98 → 784.09 ms，54 次媒体检查累计约 119.68 ms。各项有并发和嵌套，不能把累计计时相加当成总耗时。实验中保留 WAL 连接或额外串行写入均未带来稳定收益，保留 FULL 同步和提交前持久化。

1,000 笔待查订单按每轮 20 笔测试，原版只覆盖 20 笔。修复后覆盖全部 1,000 笔，无状态变化时零持久化。复测中假账号查找每轮中位 1.609 / 1.718 ms，核对临时 SQLite 内的原账号后为 35.435 / 36.677 ms，仍使用模拟外部查询。原账号已停用或无法验证时必须安全暂停。后续可测按账号分批查证，但不可把已停用账号退回公共登录。

### 复现性能和故障

在审查工作树根目录运行。`..\baseline` 是另一份只读的旧版检出。多项脚本使用当前工作目录的代码，所以需要从两份检出分别调用同一个脚本。删除竞态在基线检测到错账时按设计返回 1。不要针对真实数据库运行故障注入。

```powershell
$review = (Get-Location).Path
foreach ($checkout in @('..\baseline', '.')) {
    Push-Location $checkout
    try {
        python "$review\scripts\benchmark_local_reliability.py" --rows 15000 --samples 9 --tasks 1000 --files 550
        python "$review\scripts\benchmark_local_reliability.py" --rows 48 --samples 1 --tasks 12 --files 1 --locks 50000
        python "$review\scripts\benchmark_event_bus.py"
        python "$review\scripts\benchmark_plan_sweep.py" --plans 250 --rounds 3
        python "$review\scripts\benchmark_plan_sweep.py" --plans 1000 --rounds 3
        python "$review\scripts\benchmark_generation_dispatch.py" --sizes 500 1000 3000 --rounds 3 --samples 9
        python "$review\scripts\benchmark_billing_recovery.py" --repo-root . --rows 5000 --rounds 9
        python "$review\scripts\benchmark_recovery_rotation.py" --repo-root . --size 1000 --batch 20
        python "$review\scripts\benchmark_creation_api.py" --users 12 --slots 3 --replays 3 --concurrency 12
        python "$review\scripts\benchmark_creation_api.py" --users 12 --slots 3 --replays 3 --concurrency 12 --trace
        python "$review\scripts\benchmark_creation_api.py" --users 12 --slots 3 --replays 3 --concurrency 12 --operations
        python "$review\scripts\benchmark_creation_api.py" --users 80 --slots 4 --replays 1 --concurrency 24
        python "$review\scripts\check_billing_delete_races.py" --repo-root . --orders 100 --replays 4
    } finally {
        Pop-Location
    }
}
python scripts/benchmark_upscale_source.py --mib 64 --samples 7
python scripts/benchmark_recovery_rotation.py --repo-root . --size 1000 --batch 20 --lookup
python scripts/benchmark_plan_sweep.py --plans 1000 --rounds 3 --probe
python scripts/benchmark_plan_sweep.py --plans 250 --rounds 3 --stop
```

## 验收进度与停止位置

按用户要求于 2026-12-30 北京时间 02:50 收工。代码停在 `a7dd540`，未发布。以下统计按版本区分。最后三项主动中止的日志退出码为 1，未判为通过或代码回归。

| 项目 | 基线 d8fd54a | 最后完整结果与范围 |
| --- | --- | --- |
| 后端 unittest | 831 项，830 通过，1 跳过，244.013 秒 | `cbf76ca` 在 Python 3.10.11、3.11.5、3.12.11 均 1,468 项，1,467 通过，1 项需 POSIX 文件权限，分别 339.367、322.874、320.936 秒。之后调价和重试组合 285 通过，快照检查 12 通过。最终候选 3.10 和 3.12 重跑中止，3.11 未重跑 |
| 前端 | 215 通过 | 240 通过，lint、typecheck、构建、生成价格契约及 160 个工具操作契约通过。Bridge 的 17 项含在 240 内 |
| Playwright | 164 通过 | `cbf76ca` 无重跑 215 项通过，433.97 秒。之后价格提示的局部验证通过。最新全量已完成 89 项后中止 |
| Android | 124 项，19 套件，10 模块，Debug 构建成功 | 最新 222 项，30 套件，11 模块，无跳过和失败。326 项 Gradle 任务全部执行，Debug 构建 79 秒，有 Gradle 10 弃用警告 |
| 其他本地检查 | 未设同口径基线 | Windows 18 项、Comfy Worker 8 项、Bridge 17 项通过。Windows EXE 和 Debug APK 已重建。下文桌面运行与本地更新包往返来自 `cbf76ca`，未对最新 EXE 重做同一流程 |

新候选补测 250 笔删除与 2,000 次重放，耗时 26.92 秒。仅 250 笔扣款，余额 32,500，剩余订单 0，完整性正常。9 种生成重启和两种旧版数据库升级均在新候选重跑。导演跨轮重启使用上一完整验证轮次。

最新 APK 位于审查工作树 `android-native/app/build/outputs/apk/debug/app-debug.apk`，SHA-256 为 `77dcf990b7e0b0ee9255013f4c55179b78d83d03ea6d41092c56a76a8a94787b`。Windows 文件在 `..\desktop-prerelease\desktop\dist\DreaminaStudio-v1.1.0-win-x64.exe`，SHA-256 为 `a55ab93ceae62734a713638a11cf0e2a1a864202017c1cb00db1f89225dbf8c5`。版本号分别沿用 1.0.0 构建 1 和 1.1.0 构建 2，不作分发。

### 未验收与环境记录

- 仍需补跑最终全量、重做桌面包验证、核对正式签名及实际服务商行为。真实付费通道、生产数据库、外部邮件和线上发布没有使用。真实设备、Android 最终界面、系统键盘、文件选择器与后台恢复、macOS、iOS、Linux 权限均未通过本轮实机验证。
- Android 15 模拟器试验期间 Windows 意外重启，原因不明，未把该轮计为通过。软件模拟后备路径启动失败。仅修复了隔离测试工作树损坏的 Git 元数据，已保留恢复副本。原工作区 HEAD 和状态与开始时一致。
- 离线 npm 安装缺少 zwitch，采用与锁文件核对的本机已有依赖。本轮使用 Node 24.14.0、npm 11.9.0、JBR 25.0.4.1。补充 Python 测试环境时 Python Install Manager 自行更新到 26.4。早期短剧测试可能在临时 HOME 下调用了已安装 CLI 的令牌池查询，没有发现实际生成或用户资料读取。之后以显式替身和命令保护隔离。
- 自动审查以潜在网络安全风险为由拒绝了对 `6aa6cbe` 的一次额外只读代理复审，未执行该项。该提交的集成检查与删除后重放、旧缓存回填回归已完成。未把被拒的独立复审计入通过项。
- 审查可用 `git log --first-parent --oneline d8fd54a..qa/1229-review` 和 `git diff --stat d8fd54a..qa/1229-review`。在补足中止的验证前维持内测。切换前确认待查订单和账号归属，备份数据和媒体。产生新交易后不要用旧快照直接覆盖新账本。

## 从用户入口核对的场景

### 生成、审查和重启

- 在一次性账号目录中，用同一 SQLite 和媒体目录先后启动两个 FastAPI 进程。分别在排队、上游已经受理但本地还没有编号、写好编号、结果就绪、旧记录、媒体暂时不可读、提交完成、退款待写、账号重排这九个时点切断并恢复。检查的是模拟子进程实际收到的命令和参数。
- 无回执时，原单停在 `manual_reconciliation`，不重提、不误报交付。随后在同一账号新建独立订单成功，账本只有两笔各 10 分。原编号已落盘的情形继续查询原号。中途未写完的退款只能补一次。复验中有回执的场景因 30 秒租约与轮询约等了 42.03 秒，重启恢复并非瞬时。
- 导演全托管场景跨过首轮重试上限。进程切断前 33 单、32 次模拟受理、64 条流水，余额 980。重启后仍是 33 单、64 条流水、余额 980，受理数增加到 33，最后只交付一次，租约归零。另测只允许一次与输入被拒，各为一单、一扣一退、余额 1000。
- 导演交付是按镜头选择的 ZIP。浏览器测试实际解压包，用 FFmpeg 在包外按顺序拼接，再核对 3 帧红色和 3 帧蓝色、1.2 秒时长，排除未采用的绿色重拍。这个验证不代表客户端内置了自动剪辑或导出整片功能。

### 客户端

- Web 用 Chromium 覆盖首次注册、引导、登录、手机视口与触摸、文件选择、上传失败与重排、刷新和草稿、进度、网络恢复、账号切换、导演同价重编与历史。补测在 375 × 740 检查价格说明和操作按钮一起可见，并检查辅助功能描述。窗口缩放与模拟键盘不能证明手机系统输入法或相册授权实际可用。
- Android 用真实 Kotlin 仓库、Retrofit 和 OkHttp 连接一次性 FastAPI。共 59 个 HTTP 响应，2 个账号、2 份参考素材、2 次连接顺序收齐 380 条通知。旧批准、已撤销的导演跟进与创作台重试都返回 409。模拟生成 4 次、扣 4 次、退 1 次、余额 970，SQLite 完整性检查通过。此项与 Gradle 默认单元测试独立。
- Windows 在隐藏的 WebView2 测试宿主中加载实际静态包，分别用两个站点和账号验证登录、会话、继续对话、截断回复、下载和清理。另用两个 Chromium 页面，经过 C# 回环代理、本地 FastAPI、真实调度器和临时 SQLite。预览使用区间响应 206，历史返回 200，过期确认与旧开关返回 409。另一页选回首版后，正在播放绿色重拍的页面下载到选中的蓝色首版。最终 6 次模拟生成、6 扣 1 退、净扣 50、余额 950。
- 核对两个同版本站点的 OTA 切换、重启和下载校验。无效摘要与不完整的文件响应均被拒绝。两个后台采用不同 API 前缀，相同版本号也按站点区分。本地管理接口的测试客户端上传、查询、下载并逐字节核对 Debug APK、Windows EXE 和 100 个网页文件。不存在公网发布请求。
- 前几轮桌面检查分别遇到媒体还未加载完成时点击采用按钮超时、报价未到时以零上限触发 409。确认均无额外扣款后，测试改为等待页面上的实际报价和可播放元数据。检查同页修改、撤回、迟到回复和实际归档内容，未关闭价格校验或使用整套失败重跑掩盖问题。

## 如何重跑验收

在只含受版本控制文件的工作树中运行。准备兼容 `backend/requirements.txt` 的 Python 环境、锁文件对应的 npm 依赖、Playwright Chromium、FFmpeg 及 ffprobe。使用开发环境、一次性数据目录，不要复制生产配置、登录目录或签名材料。以下命令按项目根目录编写。Windows 下如有多套 Python，请先激活目标版本的虚拟环境。

```powershell
$env:CI = 'true'
$env:ENV = 'development'
$env:DREAMINA_DATA_DIR = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
python scripts/run_isolated_backend.py
python scripts/run_isolated_backend.py -v backend.test_billing_recovery backend.test_studio_followup backend.test_release_snapshot
python scripts/check_generation_restart.py
python scripts/check_director_restart.py --once
python scripts/check_director_restart.py --invalid
python scripts/check_director_restart.py
python scripts/check_billing_delete_races.py --repo-root . --orders 250 --replays 8
npm.cmd test
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run contract:check
python scripts/export_agent_tools.py --check
npm.cmd run build
$env:DS_QA_CONCAT = '1'
npm.cmd run test:browser -- --reporter=list --retries=0
node.exe --import tsx --test tools/agent_bridge/bridge.test.js
python -m unittest discover -s tools/comfy_worker -p 'test_*.py' -v
python -m unittest discover -s tests/desktop -p 'test_*.py' -v
```

`scripts/run_isolated_backend.py` 默认执行 `unittest discover -s backend -p 'test_*.py' -v`，替换 HOME、令牌文件和数据目录，移除供应商相关环境变量，校验 Python 进程的网络与命令保护已经生效。这是针对受信任代码的测试辅助，不能充当操作系统沙箱。其他独立脚本需要各自的本地测试环境。单独调用 Bridge 的 Node 测试时必须使用项目配置的 `--import tsx`，否则不能解析省略扩展名的导入。

Android 需要安装 SDK 37 和配套 JDK，Gradle 依赖已缓存。Windows 需要 WebView2 运行时、编译器和已缓存的 SDK。桌面打包复用本次构建的 `dist`，在独立工作树执行，未调用上传、复制到公开下载目录或创建快捷方式的选项。

```powershell
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
python tests/android/network_e2e.py
.\android-native\gradlew.bat -p android-native testDebugUnitTest :app:assembleDebug --offline --rerun-tasks --no-build-cache --no-daemon --max-workers=2 --console=plain
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\release_desktop.ps1 -SkipWebBuild -SkipPublicCopy -ServerUrl http://127.0.0.1:34781
python tests/desktop/webview_e2e.py --sdk desktop/.cache/webview2
python tests/desktop/workspace_e2e.py --bundle desktop/build/web-dist.zip
python tests/desktop/release_roundtrip.py --apk android-native/app/build/outputs/apk/debug/app-debug.apk --exe desktop/dist/DreaminaStudio-v1.1.0-win-x64.exe --dist dist
```

`-ServerUrl` 只指定发布上传地址，不能把 EXE 的默认站点改到本机。未启动会默认请求正式站点的 EXE。宿主测试使用实际 C# 代码、临时配置及回环站点。
