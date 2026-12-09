package xyz.dreaminastudio.core.model

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EcosystemModelsAndShareTest {

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        coerceInputValues = true
        encodeDefaults = true
    }

    @Test
    fun `extractSupportedVideoUrl handles bilibili short links`() {
        assertEquals(
            "https://b23.tv/AbCd12/",
            ShareLinkExtractor.extractSupportedVideoUrl("https://b23.tv/AbCd12"),
        )
        assertEquals(
            "https://b23.tv/XyZ99/",
            ShareLinkExtractor.extractSupportedVideoUrl("【绝区零小剧场】快来看 http://b23.tv/XyZ99?share_source=copy_web"),
        )
    }

    @Test
    fun `extractSupportedVideoUrl preserves page query param and strips tracking params on bilibili full links`() {
        assertEquals(
            "https://www.bilibili.com/video/BV1xx411c7mD/?p=2",
            ShareLinkExtractor.extractSupportedVideoUrl(
                "https://www.bilibili.com/video/BV1xx411c7mD?p=2&spm_id_from=333.788.recommend_more_video.0",
            ),
        )
        assertEquals(
            "https://www.bilibili.com/video/av123456/?p=3",
            ShareLinkExtractor.extractSupportedVideoUrl(
                "推荐视频 https://m.bilibili.com/video/av123456/?p=3&from=search 非常好看",
            ),
        )
        assertEquals(
            "https://www.bilibili.com/video/BV1ab411c7mD/",
            ShareLinkExtractor.extractSupportedVideoUrl(
                "https://bilibili.com/video/BV1ab411c7mD/?p=abc",
            ),
        )
    }

    @Test
    fun `extractSupportedVideoUrl handles douyin share copy and full video links`() {
        val shareCopy = "4.89 复制打开抖音，看看【创作者的作品】绝区零二创小剧场 https://v.douyin.com/iRNB567/复制此链接，打开Dou音搜索，直接观看视频！"
        assertEquals(
            "https://v.douyin.com/iRNB567/",
            ShareLinkExtractor.extractSupportedVideoUrl(shareCopy),
        )
        assertEquals(
            "https://www.douyin.com/video/7350123456789012345",
            ShareLinkExtractor.extractSupportedVideoUrl("https://www.douyin.com/video/7350123456789012345/"),
        )
    }

    @Test
    fun `extractSupportedVideoUrl rejects unsupported hosts and invalid paths`() {
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl(""))
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl("没有链接的纯文本"))
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl("https://www.bilibili.com/read/cv123456"))
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl("https://b23.tv/not/a/short/id"))
        assertNull(ShareLinkExtractor.extractSupportedVideoUrl("ftp://b23.tv/AbCd12"))
    }

    @Test
    fun `deserializes and serializes BillingOverview`() {
        val raw = """
            {
              "balance": 420,
              "workspacePetAwake": true,
              "firstRechargeAvailable": true,
              "firstTrialCheckoutAvailable": false,
              "pricing": {
                "videoModels": {"seedance2.0fast": 10},
                "videoResolutionMultipliers": {"720p": 1, "1080p": 2},
                "imageModels": {"5.5": {"2k": 6}},
                "creditYuanHint": 0.076
              },
              "packages": [
                {
                  "id": "starter_100",
                  "label": "Standard",
                  "credits": 100,
                  "priceCny": 8.0,
                  "originalPriceCny": 12.0,
                  "firstPurchaseOnly": false,
                  "enabled": true,
                  "purchaseUrl": "https://shop.example.com/100",
                  "badge": "热销"
                }
              ],
              "redeemRechargeEnabled": true,
              "rechargeProductUrls": {"starter_100": "https://shop.example.com/100"},
              "transactions": [
                {
                  "id": "credit-1",
                  "userId": "u-1",
                  "userEmail": "user@example.com",
                  "type": "recharge",
                  "amount": 100,
                  "balanceAfter": 420,
                  "description": "兑换码到账",
                  "createdAt": 1700000000.5,
                  "packageId": "starter_100",
                  "priceCny": 8.0
                }
              ]
            }
        """.trimIndent()

        val overview = json.decodeFromString(BillingOverview.serializer(), raw)
        assertEquals(420, overview.balance)
        assertTrue(overview.workspacePetAwake)
        assertTrue(overview.redeemRechargeEnabled)
        assertEquals(1, overview.packages.size)
        assertEquals("starter_100", overview.packages[0].id)
        assertEquals(10, overview.pricing.videoModels["seedance2.0fast"])
        assertEquals(1, overview.transactions.size)
        assertEquals(100, overview.transactions[0].amount)
    }

    @Test
    fun `deserializes InspirationReportRecord and enforces exact 8 fields on InspirationAnalysisInput`() {
        val raw = """
            {
              "id": "rep-1",
              "status": "completed",
              "title": "链接拆解 · BV1xx411c7mD",
              "createdAt": 1700000100.0,
              "sourceUrl": "https://www.bilibili.com/video/BV1xx411c7mD/",
              "error": null,
              "stage": "writing",
              "referenceId": "",
              "characters": "星见雅, 哲",
              "creativeDirection": "轻喜剧日常",
              "audienceNotes": "弹幕喜欢反差萌",
              "report": {
                "title": "反差萌日常拆解",
                "summary": "前三秒建立反差笑点。",
                "timeline": [
                  {
                    "start": 0.0,
                    "end": 3.5,
                    "beat": "冷面角色突然认真挑零食",
                    "dialogue": "这个口味限购两包。",
                    "screenText": "全店限购",
                    "uncertainty": ""
                  }
                ],
                "insights": [
                  {
                    "at": 1.2,
                    "observation": "一本正经讲冷笑话",
                    "hypothesis": "人设反差拉高完播率",
                    "audienceEvidence": "弹幕喜欢反差萌"
                  }
                ],
                "ideas": [
                  {
                    "title": "超市限购对决",
                    "premise": "两人在便利店抢最后一盒联名零食",
                    "opening": "特写货架最后一盒",
                    "interaction": "表面礼让实则互不相让",
                    "ending": "发现自己拿错货架",
                    "borrow": "一本正经的荒诞感"
                  }
                ],
                "coverage": "sampled_video",
                "duration": 42.0,
                "hasAudio": true
              }
            }
        """.trimIndent()

        val record = json.decodeFromString(InspirationReportRecord.serializer(), raw)
        assertEquals("rep-1", record.id)
        assertEquals("completed", record.status)
        assertNotNull(record.report)
        assertEquals(1, record.report?.timeline?.size)
        assertEquals(1, record.report?.insights?.size)
        assertEquals(1, record.report?.ideas?.size)
        assertEquals("超市限购对决", record.report?.ideas?.first()?.title)

        val input = InspirationAnalysisInput(
            sourceUrl = "https://b23.tv/AbCd12/",
            characters = "星见雅",
            allowAnalysis = true,
            analysisProvider = "deepseek",
        )
        val encodedObj = json.parseToJsonElement(
            json.encodeToString(InspirationAnalysisInput.serializer(), input),
        ).jsonObject
        assertEquals(
            setOf(
                "referenceId",
                "sourceUrl",
                "characters",
                "creativeDirection",
                "transcript",
                "audienceNotes",
                "allowAnalysis",
                "analysisProvider",
            ),
            encodedObj.keys,
        )
    }

    @Test
    fun `deserializes AccountSettings NotificationRecord and LibraryAsset`() {
        val settingsRaw = """
            {
              "creationDefaults": {
                "taskType": "image2video",
                "model": "seedance2.0fast",
                "ratio": "9:16",
                "resolution": "1080p",
                "duration": 8,
                "folderKey": "folder:unfiled"
              },
              "directorDefaults": {
                "taskType": "text2video",
                "frameImageModel": "5.5",
                "style": "电影感"
              },
              "notifications": {
                "taskCompleted": true,
                "taskFailed": false,
                "lowBalance": true
              },
              "lowBalanceThreshold": 250
            }
        """.trimIndent()
        val settings = json.decodeFromString(AccountSettings.serializer(), settingsRaw)
        assertEquals("image2video", settings.creationDefaults.taskType)
        assertEquals(8, settings.creationDefaults.duration)
        assertFalse(settings.notifications.taskFailed)
        assertEquals(250, settings.lowBalanceThreshold)

        val notificationRaw = """
            {
              "id": "notif-1",
              "eventKey": "run_done:run-1",
              "recipientUserId": "u-1",
              "type": "task_completed",
              "severity": "success",
              "title": "视频生成完成",
              "message": "你的镜头已渲染完成",
              "actionPath": "#/tasks",
              "actionLabel": "查看结果",
              "entityId": "run-1",
              "createdAt": 1700000200.25,
              "readAt": null
            }
        """.trimIndent()
        val notification = json.decodeFromString(NotificationRecord.serializer(), notificationRaw)
        assertEquals("notif-1", notification.id)
        assertNull(notification.readAt)

        val assetRaw = """
            {
              "id": "ref-abc",
              "name": "星见雅正视图.png",
              "mediaType": "image",
              "size": 204800,
              "createdAt": 1700000300.0,
              "category": "character",
              "thumbUrl": "/api/agent/uploads/ref-abc/thumb?expires=999&signature=sig"
            }
        """.trimIndent()
        val asset = json.decodeFromString(LibraryAsset.serializer(), assetRaw)
        assertEquals(LibraryCategory.CHARACTER, asset.category)
        assertEquals(204800L, asset.size)

        val reEncoded = json.encodeToString(
            LibraryAssetOrderPayload.serializer(),
            LibraryAssetOrderPayload(category = LibraryCategory.SCENE, ids = listOf("ref-1", "ref-2")),
        )
        assertTrue(reEncoded.contains("\"category\":\"scene\""))
    }
}
