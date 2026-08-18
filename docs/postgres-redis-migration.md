# Postgres / Redis 迁移方案

状态：设计稿（未实施）。本轮已完成的前置改造——令牌吊销（tokenVersion）
与进程内事件总线——都按“可平移到 Redis/Postgres”的方式设计，本文说明为什么
需要迁移、目标架构、分阶段路线与风险。

## 1. 为什么要迁移

当前后端是**单进程有状态架构**：

| 组件 | 现状 | 约束 |
| --- | --- | --- |
| 持久化 | SQLite（WAL + `BEGIN IMMEDIATE`） | 单写者；多实例部署会互相覆盖 |
| 任务队列 | `asyncio.Queue`（进程内） | 重启丢失排队顺序，无法跨实例 |
| 调度器 | `GenerationScheduler` 进程内槽位计数 | 并发上限只在单进程内有效 |
| 实时推送 | `event_bus.EventBus` 进程内 pub/sub | 仅对同进程的连接生效 |
| 限流/幂等 | 进程内字典 + SQLite 记录 | 多实例下限流失效、幂等键可能冲突 |
| 文件 | 本地磁盘 `uploads/`、`outputs/` | 实例间不共享 |

只要这些组件留在进程内，水平扩容就只能靠“粘性会话 + 每实例一套账号池”，
运维成本高于收益。迁移目标是：**后端无状态化，可运行 N 个 worker**。

## 2. 目标架构

```
                 ┌────────────┐
   Nginx ──────► │ FastAPI ×N │ ──► Postgres（事实源）
                 └─────┬──────┘
                       │
                 ┌─────▼──────┐
                 │   Redis    │  队列 / 锁 / pub-sub / 限流 / 幂等
                 └────────────┘
   uploads/outputs → 对象存储（S3 兼容）或共享卷
```

- **Postgres**：users、agent_runs、shots、credit_transactions、
  recharge_requests、notifications、notification_deliveries、metadata
  全部平移；`payload TEXT` JSON 列保留，避免一次性拆列。
- **Redis**：
  - 生成任务队列：Redis Stream（替代 `asyncio.Queue`），带消费者组，
    天然支持 ack/重试/死信；
  - 调度槽位与账号租约：`SET NX` + TTL 租约（替代
    `jimeng_account_pool` 的 SQLite 租约表）；
  - 实时事件：Redis Pub/Sub 或 Stream 替换 `EventBus`，
    `user:{id}` topic 语义不变；
  - 登录/注册限流：Redis 计数窗口（替代 `BoundedFailureLimiter`）；
  - 幂等键：`SET key runId NX EX` 原子判重。
- **令牌吊销**：`tokenVersion` 已入库，多实例下无需共享内存即可生效；
  如需亚秒级全局失效，可把版本号缓存进 Redis。

## 3. 代码改造面

1. **StateStore 驱动层**：现 `state_store.py` 内聚了全部 SQL。
   建议引入 SQLAlchemy 2.x（async），先保持 SQL 语义不变做
   SQLite→Postgres 双方言适配，再逐步把 `payload` JSON 中高频查询字段
   （status、userId、createdAt）提为正式列并加索引。
2. **EventBus 接口不变**：`subscribe/unsubscribe/publish` 语义保留，
   实现切换为 Redis 适配器；SSE 路由不需要改。
3. **GenerationScheduler**：槽位计数改为 Redis 原子计数；
   `submit_many` 入队改写 Stream；worker 改为独立消费者进程
   （可先保留在 Web 进程内作为过渡）。
4. **文件**：`uploads/outputs` 改对象存储；签名 URL 逻辑
   （`sign_output_url`）保留，目标改为预签名 URL。
5. **配置**：`DREAMINA_DATABASE_URL` 已支持 URL 形式，扩展为
   `postgresql+asyncpg://…`；新增 `DREAMINA_REDIS_URL`。

## 4. 分阶段路线

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| P0 | 备份与演练：`scripts/backup_database.py` 进 cron；做一次 SQLite→Postgres 的 `pgloader` 试迁 | 备份恢复演练通过 |
| P1 | 引入 SQLAlchemy 双方言 StateStore，CI 跑 SQLite 全量测试 | 106 测试在 SQLite 方言全绿 |
| P2 | 本地 compose 增加 Postgres/Redis profile，跑 Postgres 方言测试 | 同一测试套件双方言全绿 |
| P3 | EventBus/限流/幂等切 Redis；调度器队列切 Stream | SSE 推送、限流在双实例下行为一致 |
| P4 | 生产切换：双写观察窗口 → 读切 Postgres → 停 SQLite 写 | readiness 全绿、错误率无抬升 |
| P5 | 扩容：运行第 2 个 Web 实例验证无状态化 | 双实例下登录/提交/推送正常 |

## 5. 风险与对策

- **事务语义差异**：SQLite `BEGIN IMMEDIATE` 的串行写在 Postgres 下要显式
  使用 `SELECT … FOR UPDATE`（用户余额变更处）。迁移时逐条复核
  `apply_credit_change` 的并发路径。
- **JSON 查询性能**：`json_extract` 谓词在 Postgres 改为
  `payload->>'…'` + 表达式索引，先补基准再切流。
- **回滚**：每阶段保持 SQLite 可回切（双写期间两侧都可读），
  P4 前不删旧库。
- **运维面扩大**：Redis/Postgres 需要监控与备份策略，先把
  `/metrics` 接入现有采集，再上状态依赖。
