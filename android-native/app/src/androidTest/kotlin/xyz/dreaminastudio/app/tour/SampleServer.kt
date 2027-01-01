package xyz.dreaminastudio.app.tour

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.put
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okio.Buffer
import xyz.dreaminastudio.core.model.*
import xyz.dreaminastudio.core.network.DreaminaJson

/**
 * An in-process server with made-up content, so that every screen can be opened
 * and photographed without an account, a network or a real person's data.
 */
class SampleServer(private val replyPace: Long = 90, private val picture: (String) -> ByteArray) {
    private val server = MockWebServer()
    private val json = DreaminaJson.instance
    private val now = System.currentTimeMillis() / 1000.0

    val url: String get() = "http://127.0.0.1:${server.port}"

    fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = route(
                request.method.orEmpty(),
                request.requestUrl?.encodedPath.orEmpty().trimStart('/'),
                request.body,
            )
        }
        server.start(java.net.InetAddress.getByName("127.0.0.1"), 0)
    }

    /** Long-polling requests can outlive the tour, and a slow shutdown is not a failed picture. */
    fun stop() {
        runCatching { server.shutdown() }
    }

    private fun <T> ok(serializer: KSerializer<T>, value: T) =
        text(json.encodeToString(serializer, value))

    private fun text(body: String) = MockResponse()
        .setHeader("Content-Type", "application/json; charset=utf-8")
        .setBody(body)

    private fun sample(name: String) = MockResponse()
        .setHeader("Content-Type", "image/webp")
        .setHeader("Cache-Control", "max-age=3600")
        .setBody(Buffer().write(picture(name)))

    private fun stream() = MockResponse()
        .setHeader("Content-Type", "text/event-stream")
        .setBody(": open\n\n" + " ".repeat(512))
        .throttleBody(9, 1, TimeUnit.HOURS)

    private val talks = ConcurrentHashMap<String, List<DirectorWireMessage>>()

    /** A reply that arrives the way a real one does: a thought first, then the text in uneven pieces. */
    private fun reply(request: DirectorChatRequest): MockResponse {
        val said = request.messages.last()
        val replyId = "sample-reply-${said.id}"
        talks[request.id] = talks[request.id].orEmpty() + listOf(
            DirectorWireMessage(said.id, "user", said.parts.map { textPart(it.text) }), DirectorWireMessage(replyId, "assistant", listOf(textPart(SampleReply))),
        )
        val lines = buildList {
            add(mapOf("type" to "start", "messageId" to replyId))
            add(mapOf("type" to "text-start", "id" to "t"))
            var at = 0
            val sizes = intArrayOf(7, 3, 12, 5, 9, 16, 4, 11)
            while (at < SampleReply.length) {
                val to = (at + sizes[size % sizes.size]).coerceAtMost(SampleReply.length)
                add(mapOf("type" to "text-delta", "id" to "t", "delta" to SampleReply.substring(at, to)))
                at = to
            }
            add(mapOf("type" to "text-end", "id" to "t"))
            add(mapOf("type" to "finish"))
        }
        val body = lines.joinToString("") { line ->
            "data: " + buildJsonObject { line.forEach { (key, value) -> put(key, value) } } + "\n\n"
        } + "data: [DONE]\n\n"
        return MockResponse().setHeader("Content-Type", "text/event-stream").setBody(body)
            .setHeadersDelay(700, TimeUnit.MILLISECONDS).throttleBody(170, replyPace, TimeUnit.MILLISECONDS)
    }

    private fun route(method: String, path: String, body: Buffer): MockResponse = when {
        path == "studio-agent/chat" && method == "POST" -> reply(json.decodeFromString(DirectorChatRequest.serializer(), body.readUtf8()))
        path.startsWith("sample/") -> sample(path.removePrefix("sample/"))
        path.startsWith("agent/uploads/") && method == "GET" ->
            sample(assets.firstOrNull { it.id == path.split('/')[2] }?.thumbUrl?.removePrefix("/sample/") ?: "hero.webp")
        path.endsWith("/events") || path.endsWith("/stream") -> stream()
        path == "auth/me" -> ok(PublicUser.serializer(), user)
        path == "auth/login" || path == "auth/refresh" ->
            ok(AuthResponse.serializer(), AuthResponse("sample-token", user))
        path == "app/android/latest" -> ok(AndroidReleaseCheckResponse.serializer(), AndroidReleaseCheckResponse())
        path == "agent/runs" && method == "GET" -> ok(ListSerializer(AgentRun.serializer()), runs)
        path.startsWith("agent/runs/") && path.endsWith("/quote") ->
            ok(FollowUpQuoteResponse.serializer(), FollowUpQuoteResponse("2k", "standard", 36))
        path.startsWith("agent/runs/") -> ok(
            AgentRun.serializer(),
            runs.firstOrNull { it.id == path.split('/')[2] } ?: runs.last(),
        )
        path == "agent/history/group" -> ok(
            HistoryGroupDetailResponse.serializer(),
            HistoryGroupDetailResponse(
                title = "海边短片",
                total = 4,
                counts = HistoryCounts(completed = 4, all = 4),
                time = now,
                runs = runs.filter { it.status == "completed" }.take(4),
            ),
        )
        path == "agent/history" -> ok(
            HistoryPageResponse.serializer(),
            HistoryPageResponse(
                items = groups,
                counts = HistoryCounts(completed = 18, active = 2, failed = 1, all = 21, single = 15, director = 6),
                total = groups.size,
            ),
        )
        path == "agent/folders" -> ok(
            OutputFoldersResponse.serializer(),
            OutputFoldersResponse(
                listOf(
                    OutputFolder("folder:unfiled", "未归档", 9, system = true),
                    OutputFolder("folder:sea", "海边短片", 6, now - 3600, now - 86400 * 4),
                    OutputFolder("folder:tea", "茶饮广告", 5, now - 86400, now - 86400 * 9),
                ),
            ),
        )
        path == "studio-agent/models" -> ok(DirectorModelAvailability.serializer(), DirectorModelAvailability())
        path == "studio-agent/conversations" ->
            ok(ListSerializer(DirectorConversationSummary.serializer()), conversations)
        path.endsWith("/activity") -> ok(
            DirectorConversationActivity.serializer(),
            DirectorConversationActivity(exists = true, uiMessageCount = 4, messageCount = 4, updatedAt = now - 600),
        )
        path.startsWith("studio-agent/conversations/") -> {
            val id = path.substringAfter("studio-agent/conversations/").substringBefore('/')
            val title = conversations.firstOrNull { it.id == id }?.title ?: conversation.title
            val said = talks[id]
            ok(
                DirectorConversationDetail.serializer(),
                when {
                    said == null -> conversation.copy(id = id, title = title)
                    conversations.any { it.id == id } -> conversation.copy(
                        id = id, title = title, messages = conversation.messages + said, totalMessages = 4 + said.size,
                    )
                    else -> conversation.copy(id = id, title = "海边短片的节奏", messages = said, totalMessages = said.size)
                },
            )
        }
        path.startsWith("studio-agent/actions/") -> ok(StudioActionView.serializer(), plan)
        path == "agent/assets" && method == "GET" -> ok(ListSerializer(LibraryAsset.serializer()), assets)
        path == "inspiration/config" -> ok(
            InspirationConfig.serializer(),
            InspirationConfig(
                searchAvailable = true, searchProvider = "web", analysisAvailable = true, analysisProvider = "sample",
                linkAvailable = true, bilibiliDownloadAvailable = true, videoAvailable = true,
            ),
        )
        path == "inspiration/reports" -> ok(ListSerializer(InspirationReportRecord.serializer()), reports)
        path.startsWith("inspiration/reports/") -> ok(InspirationReportRecord.serializer(), reports.first())
        path == "billing/me" -> ok(BillingOverview.serializer(), billing)
        path == "billing/packages" -> ok(ListSerializer(RechargePackage.serializer()), billing.packages)
        path == "notifications/banner" -> text("null")
        path == "notifications" -> ok(ListSerializer(NotificationRecord.serializer()), notifications)
        path == "notifications/read-all" ->
            ok(ReadAllNotificationsResponse.serializer(), ReadAllNotificationsResponse(2))
        path == "auth/me/settings" -> ok(AccountSettings.serializer(), AccountSettings())
        path == "auth/me/logins" -> ok(
            ListSerializer(LoginEvent.serializer()),
            listOf(
                LoginEvent("l1", "password", "192.0.2.10", "Android 16 · 梦之镜", now - 900),
                LoginEvent("l2", "password", "192.0.2.24", "Windows · 梦之镜桌面版", now - 86400 * 2),
            ),
        )
        path == "auth/me/usage" -> ok(
            AccountUsage.serializer(),
            AccountUsage(
                monthStart = now - 86400 * 20,
                month = UsageCounts(12, 31, 860),
                total = UsageCounts(148, 402, 9650),
                storage = StorageUsage(186_000_000, 24, 1_073_741_824, 200),
            ),
        )
        path == "auth/me/mfa" -> ok(MfaStatusResponse.serializer(), MfaStatusResponse())
        path == "auth/me/mfa/setup" -> ok(
            MfaSetupResponse.serializer(),
            MfaSetupResponse(
                secret = "EXAMPLE2SAMPLE3KEY",
                otpauthUri = "otpauth://totp/sample",
                recoveryCodes = List(8) { "sample-%02d".format(it + 1) },
            ),
        )
        else -> MockResponse().setResponseCode(404).setHeader("Content-Type", "application/json")
            .setBody("""{"detail":"not found"}""")
    }

    private val user = PublicUser(
        id = "u-sample",
        name = "林知夏",
        email = "zhixia@example.com",
        creditBalance = 1280,
        rechargeCount = 3,
        createdAt = now - 86400 * 200,
        emailVerifiedAt = now - 86400 * 200,
        lastLoginAt = now - 900,
        loginCount = 42,
    )

    private fun run(
        id: String,
        idea: String,
        picture: String,
        minutesAgo: Int,
        ratio: String = "16:9",
        type: String = "text2video",
        status: String = "completed",
        mode: String = "single",
        model: String = "seedance2.0_vip",
        resolution: String = "1080p",
    ): AgentRun {
        val image = type == "text2image" || type == "image2image"
        return AgentRun(
            id = id, userId = "u-sample", status = status, stage = status, progress = if (status == "completed") 100 else 0,
            creationMode = mode, taskType = type, idea = idea, duration = if (image) 0 else 8, style = "电影感", ratio = ratio,
            jimengModel = model, resolution = resolution, mediaType = if (image) "image" else "video",
            estimatedCreditCost = 48, creditCost = 48,
            scenes = if (status != "completed") emptyList() else listOf(
                AgentRunScene(
                    id = "$id-1", number = "1", status = status, progress = 100, prompt = idea,
                    mediaType = if (image) "image" else "video", mediaUrls = listOf("/sample/$picture.webp"),
                ),
            ),
            createdAt = now - minutesAgo * 60.0, updatedAt = now - minutesAgo * 60.0,
            previewUrl = if (status == "completed") "/sample/$picture.webp" else null,
            folderKey = "folder:unfiled",
        )
    }

    private val runs = listOf(
        run("r-live", "清晨的海边小镇，镜头从屋顶缓缓推向码头，渔船亮着灯", "whale", 2, status = "generating").copy(
            stage = "generating", progress = 46, generationStartedAt = now - 60, expectedGenerationSeconds = 140,
        ),
        run("r-queue", "一杯冷萃茶从高处倒入玻璃杯，冰块旋转，慢动作特写", "tpl_product", 1, status = "queued").copy(
            queue = AgentQueueInfo(phase = "queued", status = "queued", position = 3, total = 8),
        ),
        run("r1", "巨大的鲸鱼从云海中游过，孩子站在屋顶仰望", "whale", 64),
        run("r2", "雨后竹林里的石板路，晨光穿过薄雾", "forest", 95, ratio = "3:4", type = "text2image", model = "5.0", resolution = "2k"),
        run("r3", "夜晚的天台，城市灯火在远处闪烁", "tpl_atmosphere", 180, mode = "director"),
        run("r4", "复古胶片质感的人像，窗边侧光", "tpl_portrait", 300, ratio = "3:4", type = "text2image", model = "5.0", resolution = "2k"),
        run("r5", "香水瓶产品展示，水珠与柔和反光", "tpl_product", 1500, ratio = "1:1"),
        run("r6", "黄昏的湖面与远山，镜头平移", "hero", 1700),
        run("r7", "陶瓷花瓶转台展示，纯净背景", "tpl_turntable", 2900, ratio = "1:1"),
        run("r8", "海边公路上的老式汽车", "wall", 3000, ratio = "9:16", status = "failed").copy(
            error = "参考图片的比例不受支持，请换一张图片后重试。", creditRefund = 48,
        ),
    )

    private val groups = listOf(
        HistoryGroup(
            id = "folder:sea", title = "海边短片", time = now - 3600, shotCount = 6,
            counts = HistoryCounts(completed = 6, all = 6), covers = runs.subList(2, 5), runs = runs.subList(2, 5),
        ),
        HistoryGroup(
            id = "director:c1", kind = "director", title = "茶饮品牌 30 秒广告", time = now - 9000, shotCount = 6,
            counts = HistoryCounts(completed = 5, active = 1, all = 6), covers = runs.subList(4, 7), runs = runs.subList(4, 7),
            conversationId = "c1",
        ),
        HistoryGroup(
            id = "folder:unfiled", title = "未归档", time = now - 86400, shotCount = 9, system = true,
            counts = HistoryCounts(completed = 8, failed = 1, all = 9), covers = runs.subList(6, 10), runs = runs.subList(6, 10),
        ),
    )

    private val conversations = listOf(
        "茶饮品牌 30 秒广告" to 10, "海边小镇旅行短片" to 95, "毕业季回忆混剪" to 1500, "新品耳机开箱脚本" to 2900,
        "雨夜书店的故事" to 4400, "城市骑行 Vlog 分镜" to 9000, "宠物用品种草视频" to 13000,
    ).mapIndexed { index, (title, minutes) ->
        DirectorConversationSummary(
            id = "c${index + 1}", title = title, pinned = index == 1, messageCount = 4 + index,
            createdAt = now - minutes * 60.0 - 7200, updatedAt = now - minutes * 60.0,
        )
    }

    private fun shot(index: Int, title: String, prompt: String, seconds: Int, state: String) = StudioPlanShot(
        index = index, title = title, taskType = "text2video", taskLabel = "文生视频", prompt = prompt,
        composition = "中景，浅景深", cut = "叠化", model = "seedance2.0_vip", resolution = "1080p",
        duration = seconds, ratio = "16:9", credits = 48, status = state, state = state,
        takes = if (state == "completed") listOf(StudioShotTake("t$index", "video", "completed", "/sample/tpl_product.webp")) else emptyList(),
        run = if (state == "completed") StudioShotRunSummary("r5", "completed", 100, "video", true) else null,
        needsSubmission = state != "completed",
    )

    private val plan = StudioActionView(
        actionId = "a1", status = "pending", title = "冷萃茶 30 秒广告",
        summary = "从清晨茶园切到城市办公室，用一杯冷萃连接两个场景。",
        phase = "videos", totalCredits = 192, videoShotCount = 4, videoDuration = 30.0, videoCredits = 192,
        projectCredits = 192, creditBalance = 1280,
        shots = listOf(
            shot(1, "茶园清晨", "薄雾中的茶园，航拍缓缓下降，阳光刚刚越过山脊", 8, "waiting"),
            shot(2, "采摘特写", "指尖摘下嫩芽，露珠滑落，微距镜头", 6, "waiting"),
            shot(3, "冲入冰杯", "茶汤倒入装满冰块的玻璃杯，慢动作，逆光", 8, "waiting"),
            shot(4, "城市午后", "办公桌上的冷萃，窗外城市天际线，人物拿起杯子微笑", 8, "waiting"),
        ),
        createdAt = now - 500, updatedAt = now - 500,
    ).let { it.copy(videoShots = it.shots) }

    private fun textPart(text: String): JsonObject = buildJsonObject {
        put("type", "text")
        put("text", text)
        put("state", "done")
    }

    private val conversation = DirectorConversationDetail(
        id = "c1", title = "茶饮品牌 30 秒广告", updatedAt = now - 600, totalMessages = 4,
        messages = listOf(
            DirectorWireMessage("m1", "user", listOf(textPart("帮我做一支冷萃茶的 30 秒广告，清爽一点，适合夏天投放。"))),
            DirectorWireMessage(
                "m2", "assistant",
                listOf(
                    textPart(
                        "可以，我建议用两个场景来对比：\n\n- **清晨茶园**：交代原料，色调偏冷绿\n" +
                            "- **城市午后**：一杯冷萃带来的放松\n\n节奏前慢后快，最后 3 秒留给品牌露出。要不要出现人物？",
                    ),
                ),
            ),
            DirectorWireMessage("m3", "user", listOf(textPart("要，一位年轻上班族。直接出方案吧。"))),
            DirectorWireMessage(
                "m4", "assistant",
                listOf(
                    buildJsonObject {
                        put("type", "tool-propose_production_plan")
                        put("toolCallId", "tc1")
                        put("state", "output-available")
                        put("input", buildJsonObject { put("title", "冷萃茶 30 秒广告") })
                        put("output", json.encodeToJsonElement(StudioActionView.serializer(), plan))
                    },
                    textPart("方案好了，一共 4 个镜头、30 秒。确认后我就开始生成。"),
                ),
            ),
        ),
    )

    private val assets = listOf(
        "林夏 · 正面" to "tpl_portrait", "海边小镇" to "hero", "天台夜景" to "tpl_atmosphere", "竹林" to "forest",
        "云海鲸鱼" to "whale", "产品台" to "tpl_product",
    ).mapIndexed { index, (name, file) ->
        LibraryAsset(
            id = "as$index", name = name, size = 480_000L + index * 91_000, createdAt = now - 86400.0 * (index + 1),
            category = if (index == 0) LibraryCategory.CHARACTER else LibraryCategory.SCENE, thumbUrl = "/sample/$file.webp",
        )
    } + listOf("阿远" to "tpl_atmosphere", "小满" to "tpl_portrait").mapIndexed { index, (name, file) ->
        LibraryAsset(
            id = "ac$index", name = name, size = 390_000, createdAt = now - 86400.0 * (index + 2),
            category = LibraryCategory.CHARACTER, thumbUrl = "/sample/$file.webp",
        )
    }

    private val reports = listOf(
        InspirationReportRecord(
            id = "rep1", status = "completed", title = "三秒抓住注意力的咖啡短片", createdAt = now - 7200,
            sourceUrl = "https://www.bilibili.com/video/BV1example01/",
            report = InspirationReportContent(
                title = "三秒抓住注意力的咖啡短片",
                summary = "用声音先行的倒液体特写开场，第 3 秒给出人物反应，结尾回到产品。",
                timeline = listOf(
                    InspirationSegment(0.0, 3.0, "倒入咖啡的特写，环境音放大", "", "夏日限定"),
                    InspirationSegment(3.0, 9.0, "人物喝下第一口，镜头轻推", "就是这个味道", ""),
                    InspirationSegment(9.0, 15.0, "产品与品牌字幕", "", "今日上新"),
                ),
                insights = listOf(InspirationInsight(1.5, "开场没有人物，只有声音和液体", "降低理解成本，让人停下来")),
                ideas = listOf(
                    InspirationIdea("换成冷萃茶", "茶汤冲开冰块的声音做钩子", "冰块碰撞", "让人物回头看镜头", "品牌字幕", "声音先行"),
                    InspirationIdea("清晨版本", "从窗帘缝隙的光开始", "光线扫过杯子", "伸手拿杯", "出门", "三秒反转"),
                ),
                duration = 15.0,
            ),
        ),
        InspirationReportRecord(id = "rep2", status = "completed", title = "城市骑行转场合集", createdAt = now - 90000),
    )

    private val billing = BillingOverview(
        balance = 1280,
        packages = listOf(
            RechargePackage("p1", "体验包", 200, 15.0),
            RechargePackage("p2", "创作包", 1000, 68.0, 76.0, badge = "常用"),
            RechargePackage("p3", "工作室包", 5000, 320.0, 380.0),
        ),
        redeemRechargeEnabled = true,
        transactions = listOf(
            CreditTransaction("t1", "u-sample", type = "generation", amount = -48, balanceAfter = 1280, description = "文生视频", createdAt = now - 3900),
            CreditTransaction("t2", "u-sample", type = "refund", amount = 48, balanceAfter = 1328, description = "生成失败退回", createdAt = now - 7900),
            CreditTransaction("t3", "u-sample", type = "recharge", amount = 1000, balanceAfter = 1280, description = "创作包", createdAt = now - 86400 * 3),
        ),
    )

    private val notifications = listOf(
        NotificationRecord(
            "n1", type = "task_completed", severity = "success", title = "视频已生成",
            message = "「巨大的鲸鱼从云海中游过」已经可以查看。", actionPath = "#/tasks", actionLabel = "查看作品",
            entityId = "r1", createdAt = now - 3800,
        ),
        NotificationRecord(
            "n2", type = "task_failed", severity = "error", title = "任务未完成",
            message = "参考图片的比例不受支持，积分已退回。", createdAt = now - 7900,
        ),
        NotificationRecord(
            "n3", type = "system", title = "新模型上线", message = "Seedance 2.5 已可用于文生视频。",
            createdAt = now - 86400 * 2, readAt = now - 86400,
        ),
    )
}

private val SampleReply = """
可以，先把节奏定下来：全片 30 秒，分成三个镜头，每个镜头一个动作。

1. **开场**：清晨的海面，镜头从水面缓缓抬起，停在远处的灯塔上。
2. **中段**：人物沿着沙滩走来，风把衣角吹起，光线从侧面打过来。
3. **收尾**：茶杯放在礁石上，热气散开，画面慢慢暗下去。

颜色保持偏暖的低饱和，三个镜头之间用同一种光线衔接，这样剪在一起不会跳。确认后我再把每个镜头写成可以直接生成的提示词。
""".trim()
