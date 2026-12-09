package xyz.dreaminastudio.feature.inspiration

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationInsight
import xyz.dreaminastudio.core.model.InspirationReportContent
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ShareLinkExtractor

class InspirationBriefBuilderTest {

    private val sampleIdea = InspirationIdea(
        title = "奶茶店偶遇反差",
        premise = "星见雅下班后独自排队买限定甜品，被店员认出却一本正经否认",
        opening = "特写摇晃的甜品小票，星见雅压低帽檐走进镜头",
        interaction = "哲假装普通顾客递上第二杯赠饮，两人眼神试探拉扯",
        ending = "雅接过吸管轻声说只此一次，转身露出半秒微表情",
        borrow = "高频反差剪辑与三秒悬念开场",
    )

    @Test
    fun `buildDirectorBriefPrompt includes all fields and asset role annotations`() {
        val characterAsset = LibraryAsset(
            id = "asset-char-1",
            name = "miyabi_portrait.png",
            category = LibraryCategory.CHARACTER,
        )
        val sceneAsset = LibraryAsset(
            id = "asset-scene-1",
            name = "lumina_cafe_night.png",
            category = LibraryCategory.SCENE,
        )

        val prompt = InspirationBriefBuilder.buildDirectorBriefPrompt(
            idea = sampleIdea,
            customDirection = "克制反差 · 轻喜剧",
            characters = "星见雅 × 哲",
            extraNotes = "全程单场景，保留最后 2 秒留白",
            selectedAssets = listOf(characterAsset, sceneAsset),
            assetRoleAnnotations = mapOf("asset-char-1" to "星见雅"),
        )

        assertTrue(prompt.contains("【出演角色】\n星见雅 × 哲"))
        assertTrue(prompt.contains("【创作方向】\n克制反差 · 轻喜剧"))
        assertTrue(prompt.contains("【补充要求】\n全程单场景，保留最后 2 秒留白"))
        assertTrue(prompt.contains("选题：奶茶店偶遇反差"))
        assertTrue(prompt.contains("核心设定：${sampleIdea.premise}"))
        assertTrue(prompt.contains("前 3 秒开场：${sampleIdea.opening}"))
        assertTrue(prompt.contains("中段互动：${sampleIdea.interaction}"))
        assertTrue(prompt.contains("结尾收束：${sampleIdea.ending}"))
        assertTrue(prompt.contains("借鉴手法：${sampleIdea.borrow}"))
        assertTrue(prompt.contains("[角色参考] miyabi_portrait.png → 对应角色：星见雅"))
        assertTrue(prompt.contains("[场景参考] lumina_cafe_night.png"))
    }

    @Test
    fun `buildDirectorBriefPrompt omits empty optional sections and assets`() {
        val prompt = InspirationBriefBuilder.buildDirectorBriefPrompt(
            idea = sampleIdea,
            customDirection = "   ",
            characters = "",
            extraNotes = "",
            selectedAssets = emptyList(),
            assetRoleAnnotations = emptyMap(),
        )

        assertFalse(prompt.contains("【出演角色】"))
        assertFalse(prompt.contains("【创作方向】"))
        assertFalse(prompt.contains("【补充要求】"))
        assertFalse(prompt.contains("【参考素材】"))
        assertFalse(prompt.contains("【参考洞察】"))
        assertFalse(prompt.contains("【参考来源】"))
        assertTrue(prompt.contains("选题：奶茶店偶遇反差"))
    }

    @Test
    fun `buildDirectorBriefPrompt includes top two insights and source url when provided`() {
        val insights = listOf(
            InspirationInsight(at = 3.0, observation = "开场压帽动作", hypothesis = "制造反差好奇心"),
            InspirationInsight(at = 24.0, observation = "停顿半秒对视", hypothesis = "强化双人张力"),
            InspirationInsight(at = 48.0, observation = "第三条洞察", hypothesis = "应被截断不重复"),
        )

        val prompt = InspirationBriefBuilder.buildDirectorBriefPrompt(
            idea = sampleIdea,
            customDirection = "甜蜜互动",
            characters = "简 × 赛斯",
            extraNotes = "",
            selectedAssets = emptyList(),
            assetRoleAnnotations = emptyMap(),
            insights = insights,
            sourceUrl = "https://www.bilibili.com/video/BV1xx411c7mD/",
        )

        assertTrue(prompt.contains("【参考洞察】"))
        assertTrue(prompt.contains("00:03 · 开场压帽动作 · 制造反差好奇心"))
        assertTrue(prompt.contains("00:24 · 停顿半秒对视 · 强化双人张力"))
        assertFalse(prompt.contains("第三条洞察"))
        assertTrue(prompt.contains("【参考来源】\nhttps://www.bilibili.com/video/BV1xx411c7mD/"))
    }

    @Test
    fun `quickKeywordPresets exposes expected ZZZ character presets`() {
        val presets = InspirationBriefBuilder.quickKeywordPresets
        assertEquals(listOf("星见雅", "简", "艾莲", "朱鸢", "莱特", "耀嘉音"), presets)
    }

    @Test
    fun `extractSupportedShareUrl parses bilibili share copy and strips tracking query`() {
        val sharedCopy = "【绝区零小剧场】星见雅的休息日 https://www.bilibili.com/video/BV1Ab411c7De/?spm_id_from=333.1007&vd_source=xyz 快来看看！"
        val extracted = InspirationBriefBuilder.extractSupportedShareUrl(sharedCopy)
        assertEquals("https://www.bilibili.com/video/BV1Ab411c7De/", extracted)
        assertEquals(extracted, ShareLinkExtractor.extractSupportedVideoUrl(sharedCopy))
    }

    @Test
    fun `extractSupportedShareUrl parses douyin and b23 short links from glued share text`() {
        val douyinShare = "8.25 复制打开抖音，看看【绝区零作品】 https://v.douyin.com/iRNB5xK/复制此链接，打开Dou音"
        val b23Share = "看这个小剧场 https://b23.tv/abc123XYZ快去打开"

        assertEquals(
            "https://v.douyin.com/iRNB5xK/",
            InspirationBriefBuilder.extractSupportedShareUrl(douyinShare),
        )
        assertEquals(
            "https://b23.tv/abc123XYZ/",
            InspirationBriefBuilder.extractSupportedShareUrl(b23Share),
        )
    }

    @Test
    fun `extractSupportedShareUrl rejects unsupported hosts or blank input`() {
        assertNull(InspirationBriefBuilder.extractSupportedShareUrl(""))
        assertNull(InspirationBriefBuilder.extractSupportedShareUrl("   "))
        assertNull(InspirationBriefBuilder.extractSupportedShareUrl("https://example.com/video/123"))
        assertNull(InspirationBriefBuilder.extractSupportedShareUrl("https://www.bilibili.com/"))
    }

    @Test
    fun `timecode stage and coverage formatters match studio labels`() {
        assertEquals("01:05", InspirationBriefBuilder.formatTimecode(65.8))
        assertEquals("00:00 – 00:04", InspirationBriefBuilder.formatInterval(0.0, 4.2))
        assertEquals("正在下载参考视频", InspirationBriefBuilder.formatReportStage("downloading", "running"))
        assertEquals("等待拆解", InspirationBriefBuilder.formatReportStage(null, "queued"))

        val sampledReport = InspirationReportContent(
            coverage = "sampled_video",
            duration = 62.0,
            sourceDownloaded = true,
        )
        assertEquals(
            "已下载原片 · DeepSeek 关键帧拆解 · 01:02",
            InspirationBriefBuilder.formatCoverageLabel(sampledReport),
        )
    }
}
