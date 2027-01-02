# 运营日报只读接口

- 线上路径（使用仓库的 Nginx 反代）：`GET https://dreamer3.com/api/ops/briefing`；本地后端路径：`GET /ops/briefing`。
- 只接受 `Authorization: Bearer <专用 token>`。直接请求新域名 HTTPS 地址，不通过旧域名重定向发送凭据。不要使用管理员密码、管理后台会话、URL 参数或站点的 `DREAMINA_AUTH_SECRET`。
- 默认关闭：未设置合法摘要返回 404，凭据错误返回 401，成功响应禁止缓存。接口只聚合读取，不触发付款、扣积分、启动任务或修改用户数据。
- 不用传日期时，返回 UTC+8 的昨天。可用 `?date=YYYY-MM-DD` 读取过去 31 个已完整结束的自然日。金额单位均为人民币分。窗口是左闭右开。

## 数据口径

- `billing.postedRechargeFen` / `recordedExpenseFen` / `ledgerNetFen`：与「经营分析」的日账口径一致。只计站内充值流水和未作废、已记录的支出。没有金额的充值单列为 `unpricedRechargeCount`，不补猜金额。站内充值不等于支付渠道到账；`paymentSettlementNetFen` 为 `null`，直到另有对账来源。
- `generation.countUnit` 固定为 `retained_agent_run`，表示仍保留在任务库中的独立 run 记录（含重试、后续处理）。`submitted` 是所选日期创建的 run 数，`submittedStatusAsOf` 是这些 run 在读取时的状态，不是所选日的完成量、独立用户请求数、分镜数或供应商调用量。同一任务三次失败后成功，可以出现 3 条失败记录和 1 条成功记录，不能称为 3 个未解决故障或 3 位受影响用户。
- `generation.activeNow`：当前全站待处理/生成中/回收中的 run，和所选日期无关。
- `generation.topFailureCategories`：按失败 run 记录统计最多五个规范化类别（含最终成功的重试链内的失败）；不能单凭这些数量判断事故或失败的最终请求数。不返回原始错误、提示词、订单、用户和任务标识。

## 启用前检查

1. 用 `secrets.token_urlsafe(32)` 生成 43 字符的随机凭据。把原始 token 存到调用方可安全读取的密钥存储中，不粘贴到聊天、URL 或 Git；服务器仅配置该 ASCII token 的 SHA-256 十六进制摘要 `DREAMINA_BRIEFING_TOKEN_SHA256`，不含尾随换行。
2. 先在测试环境部署并且通过 HTTPS 验证：关闭时 404，启用后无凭据 401，正确凭据能取到已知历史日期的汇总，对比后台同日账面金额，并确认没有明细字段。专用凭据不能访问其他管理接口。外部代理不得记录 Authorization 或缓存响应。
3. 生产启用与日报调用是单独步骤。先验证已获授权的调用方能安全读取凭据，再开启生产数据推送。没有安全凭据存储时，可改成经批准的服务器端主动推送聚合结果，不把 token 写入日报指令。移除摘要并重建后端容器即可禁用；换摘要可以撤销旧 token。

本地后端回归测试：

```sh
python -m unittest backend.test_daily_briefing backend.test_operating_analysis -v
```
