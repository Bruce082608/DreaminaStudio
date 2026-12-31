package xyz.dreaminastudio.core.model

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DirectorTextAndContextTest {

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        coerceInputValues = true
    }

    @Test
    fun `splitAttachments separates user text and multiple reference lines`() {
        val raw = """
            请帮我拍一个江南水乡的广告短片

            〔参考素材〕ref-img-1 | image | 江南古镇.png
            〔参考素材〕ref-vid-2 | video | sample | clip.mp4
            〔参考素材〕ref-aud-3 | | bgm.mp3
            补充要求：节奏舒缓一点
        """.trimIndent()

        val parsed = DirectorMessageTextParser.splitAttachments(raw)

        assertEquals("请帮我拍一个江南水乡的广告短片\n\n补充要求：节奏舒缓一点", parsed.text)
        assertEquals(3, parsed.references.size)
        assertEquals(DirectorAttachmentRef(id = "ref-img-1", mediaType = "image", name = "江南古镇.png"), parsed.references[0])
        assertEquals(DirectorAttachmentRef(id = "ref-vid-2", mediaType = "video", name = "sample clip.mp4"), parsed.references[1])
        assertEquals(DirectorAttachmentRef(id = "ref-aud-3", mediaType = "image", name = "bgm.mp3"), parsed.references[2])
    }

    @Test
    fun `splitAttachments handles attachments only and fallback id name`() {
        val raw = "  〔参考素材〕ref-only-1 | image |  \r\n"
        val parsed = DirectorMessageTextParser.splitAttachments(raw)

        assertEquals("", parsed.text)
        assertEquals(listOf(DirectorAttachmentRef(id = "ref-only-1", mediaType = "image", name = "ref-only-1")), parsed.references)
    }

    @Test
    fun `parseNotice returns null for normal messages and strips hidden model instructions`() {
        assertNull(DirectorMessageTextParser.parseNotice("你好，帮我拆分镜"))

        val noticeRaw = """
            〔生成进度〕参考图阶段更新
            - 镜头 1：已完成
            - 镜头 2：生成失败：内容审核未通过
            〔处理要求〕
            请检查失败原因并决定是否重提。
        """.trimIndent()

        val notice = DirectorMessageTextParser.parseNotice(noticeRaw)
        assertNotNull(notice)
        assertEquals("参考图阶段更新", notice!!.title)
        assertEquals(
            listOf("- 镜头 1：已完成", "- 镜头 2：生成失败：内容审核未通过"),
            notice.lines,
        )
    }

    @Test
    fun `parseNotice uses default title when summary is empty`() {
        val notice = DirectorMessageTextParser.parseNotice("〔生成进度〕\n〔处理要求〕内部提示")
        assertNotNull(notice)
        assertEquals("生成进度", notice!!.title)
        assertTrue(notice.lines.isEmpty())
    }

    @Test
    fun `StudioContextEstimator estimates draft tokens accurately for ascii cjk and emoji`() {
        assertEquals(0, StudioContextEstimator.estimateDraftTokens(""))
        // 10 ASCII chars * 0.3 = 3.0 -> ceil = 3
        assertEquals(3, StudioContextEstimator.estimateDraftTokens("1234567890"))
        // 4 CJK chars * 1.5 = 6.0 -> ceil = 6
        assertEquals(6, StudioContextEstimator.estimateDraftTokens("江南水乡"))
        // 1 supplementary emoji (1 code point > 127) + 2 ASCII = 1*1.5 + 2*0.3 = 2.1 -> ceil = 3
        assertEquals(3, StudioContextEstimator.estimateDraftTokens("🎬hi"))
    }

    @Test
    fun `StudioContextEstimator computes composer context and clamps percent`() {
        assertNull(StudioContextEstimator.computeComposerContext(null, "hello"))
        assertNull(
            StudioContextEstimator.computeComposerContext(
                DirectorContextUsage(usedTokens = 100, maxTokens = 0),
                "hello",
            ),
        )

        val usage = DirectorContextUsage(
            usedTokens = 30_000,
            maxTokens = 64_000,
            windowTokens = 128_000,
            reservedTokens = 64_000,
            scale = 1.2,
            calibrated = true,
            calibrationSamples = 3,
            omittedTurns = 1,
        )
        // "江南水乡" = 6 draft tokens * 1.2 = 7.2 -> ceil = 8; used = 30008
        val computed = StudioContextEstimator.computeComposerContext(usage, "江南水乡")
        assertNotNull(computed)
        assertEquals(30_008, computed!!.used)
        assertEquals(64_000, computed.max)
        assertEquals(128_000, computed.window)
        assertEquals(64_000, computed.reserved)
        assertEquals(30_008.0 / 64_000.0 * 100.0, computed.percent, 0.0001)
        assertTrue(computed.calibrated)
        assertEquals(3, computed.samples)
        assertEquals(1, computed.omittedTurns)

        val overflow = StudioContextEstimator.computeComposerContext(
            usage.copy(usedTokens = 80_000),
            "hello",
        )
        assertEquals(100.0, overflow!!.percent, 0.0)
    }

    @Test
    fun `StudioContextEstimator formats compact token counts matching en-US compact notation`() {
        assertEquals("0", StudioContextEstimator.formatCompactTokens(0))
        assertEquals("850", StudioContextEstimator.formatCompactTokens(850))
        assertEquals("1K", StudioContextEstimator.formatCompactTokens(1_000))
        assertEquals("1.5K", StudioContextEstimator.formatCompactTokens(1_500))
        assertEquals("64K", StudioContextEstimator.formatCompactTokens(64_000))
        assertEquals("1M", StudioContextEstimator.formatCompactTokens(999_950))
        assertEquals("1.2M", StudioContextEstimator.formatCompactTokens(1_200_000))
    }

    @Test
    fun `parses StudioActionView for generation_plan with references videoShots takes quality and draft`() {
        val payloadJson = """
            {
              "actionId": "act_plan_001",
              "kind": "generation_plan",
              "status": "pending",
              "title": "江南水乡茶馆短片",
              "summary": "两张参考图加两个视频分镜",
              "phase": "references",
              "referenceCount": 1,
              "videoShotCount": 1,
              "totalCredits": 12,
              "videoCredits": 48,
              "projectCredits": 60,
              "videoDuration": 5.5,
              "remainingCredits": 12,
              "creditBalance": 120,
              "autoFollow": true,
              "maxAutoRetries": 30,
              "pauseReason": null,
              "directorBusy": false,
              "delivered": false,
              "reviewDisabled": false,
              "reviewRetries": 1,
              "createdAt": 1700000000.0,
              "updatedAt": 1700000010.5,
              "unknownFutureField": "ignored",
              "shots": [
                {
                  "index": 0,
                  "title": "茶馆女主",
                  "taskType": "text2image",
                  "taskLabel": "文生图",
                  "mediaType": "image",
                  "prompt": "古镇茶馆里的年轻女子",
                  "composition": "中景半身",
                  "cut": "",
                  "model": "seedream5.0",
                  "resolution": "2k",
                  "duration": null,
                  "ratio": "16:9",
                  "generateNum": 1,
                  "generatedReferenceId": "genref-1",
                  "preferredFrameImageModel": "seedream5.0",
                  "references": [],
                  "draft": {
                    "creationMode": "director",
                    "taskType": "text2image",
                    "idea": "古镇茶馆里的年轻女子",
                    "directorStyle": "胶片暖调",
                    "ratio": "16:9",
                    "jimengModel": "seedream5.0",
                    "resolution": "2k",
                    "generateNum": 1
                  },
                  "credits": 12,
                  "status": "waiting",
                  "state": "waiting",
                  "attempt": 1,
                  "autoRetriesLeft": 30,
                  "retryPrepared": false,
                  "needsSubmission": true,
                  "history": []
                }
              ],
              "videoShots": [
                {
                  "index": 1,
                  "title": "推门入画",
                  "taskType": "frames2video",
                  "taskLabel": "首尾帧",
                  "mediaType": "video",
                  "prompt": "镜头缓缓推进茶馆木门",
                  "composition": "慢推镜头",
                  "cut": "切特写倒茶",
                  "model": "seedance2.0fast",
                  "resolution": "720p",
                  "duration": 5,
                  "ratio": "16:9",
                  "generateNum": 1,
                  "references": [
                    {
                      "id": "genref-1",
                      "mediaType": "image",
                      "name": "茶馆女主",
                      "role": "主角",
                      "pending": true
                    }
                  ],
                  "credits": 48,
                  "quality": {
                    "status": "passed",
                    "reason": "主体清晰稳定"
                  },
                  "takes": [
                    {
                      "id": "run-take-1",
                      "kind": "frame",
                      "status": "completed",
                      "url": "/outputs/run-take-1/preview.png"
                    }
                  ],
                  "run": {
                    "id": "run-1",
                    "status": "generating",
                    "progress": 65,
                    "mediaType": "video",
                    "hasResult": false
                  },
                  "history": [
                    {
                      "attempt": 1,
                      "prompt": "旧提示词",
                      "outcome": "failed",
                      "error": "生成超时",
                      "reason": "重新提交"
                    }
                  ],
                  "status": "waiting",
                  "state": "waiting",
                  "attempt": 2,
                  "autoRetriesLeft": 29,
                  "retryPrepared": false,
                  "retryReason": "自动优化运镜",
                  "needsSubmission": true
                }
              ]
            }
        """.trimIndent()

        val view = json.decodeFromString(StudioActionView.serializer(), payloadJson)

        assertEquals("act_plan_001", view.actionId)
        assertEquals("generation_plan", view.kind)
        assertEquals("references", view.phase)
        assertEquals(5.5, view.videoDuration, 0.0001)
        assertEquals(120, view.creditBalance)
        assertEquals(1, view.reviewRetries)
        assertFalse(view.reviewDisabled)
        assertEquals(1, view.shots.size)
        assertEquals("genref-1", view.shots[0].generatedReferenceId)
        assertEquals("胶片暖调", view.shots[0].draft?.directorStyle)
        assertEquals(1, view.videoShots.size)
        val videoShot = view.videoShots[0]
        assertTrue(videoShot.references[0].pending)
        assertEquals("主角", videoShot.references[0].role)
        assertEquals("passed", videoShot.quality?.status)
        assertEquals("run-take-1", videoShot.takes[0].id)
        assertEquals(65, videoShot.run?.progress)
        assertEquals(1, videoShot.history.size)
        assertEquals("生成超时", videoShot.history[0].error)
    }

    @Test
    fun `parses StudioActionView for cancel_runs change action`() {
        val payloadJson = """
            {
              "actionId": "act_cancel_1",
              "kind": "cancel_runs",
              "status": "completed",
              "createdAt": 1700000100.0,
              "updatedAt": 1700000105.0,
              "runs": [
                {
                  "runId": "run-abc",
                  "result": "cancelled",
                  "error": null,
                  "idea": "雨夜街景",
                  "taskLabel": "文生视频",
                  "status": "cancelled"
                }
              ]
            }
        """.trimIndent()

        val view = json.decodeFromString(StudioActionView.serializer(), payloadJson)
        assertEquals("cancel_runs", view.kind)
        assertEquals(1, view.runs.size)
        assertEquals("run-abc", view.runs[0].runId)
        assertEquals("cancelled", view.runs[0].result)
    }

    @Test
    fun `extracts DirectorClarificationQuestion from ask_clarification tool call`() {
        val outputObj = JsonObject(
            mapOf(
                "question" to JsonPrimitive("你希望这支短片偏哪种视觉风格？"),
                "options" to JsonArray(
                    listOf(
                        JsonObject(
                            mapOf(
                                "label" to JsonPrimitive("写实电影感"),
                                "detail" to JsonPrimitive("自然光线与实景质感"),
                            ),
                        ),
                        JsonObject(
                            mapOf(
                                "label" to JsonPrimitive("国风绘本"),
                                "detail" to JsonPrimitive("水墨留白与手绘笔触"),
                            ),
                        ),
                    ),
                ),
            ),
        )
        val toolCall = DirectorMessagePart.ToolCall(
            toolCallId = "call-clarify-1",
            toolName = "ask_clarification",
            state = "output-available",
            output = outputObj,
        )

        val extracted = toolCall.toClarificationQuestion()
        assertNotNull(extracted)
        assertEquals("call-clarify-1", extracted!!.toolCallId)
        assertEquals("你希望这支短片偏哪种视觉风格？", extracted.question)
        assertEquals(listOf("写实电影感", "国风绘本"), extracted.options)
        assertEquals("自然光线与实景质感", extracted.detailedOptions[0].detail)

        val erroredCall = toolCall.copy(
            output = JsonObject(mapOf("error" to JsonPrimitive("已有问题"))),
        )
        assertNull(erroredCall.toClarificationQuestion())

        val otherTool = toolCall.copy(toolName = "get_my_balance")
        assertNull(otherTool.toClarificationQuestion())
    }
}
