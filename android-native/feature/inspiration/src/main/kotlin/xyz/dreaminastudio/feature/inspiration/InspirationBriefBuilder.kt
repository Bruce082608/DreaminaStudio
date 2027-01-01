package xyz.dreaminastudio.feature.inspiration

import java.util.Locale
import kotlin.math.floor
import xyz.dreaminastudio.core.model.InspirationIdea
import xyz.dreaminastudio.core.model.InspirationInsight
import xyz.dreaminastudio.core.model.InspirationReportContent
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ShareLinkExtractor

/**
 * Pure formatting and prompt-assembly helpers for the Inspiration research studio
 * and AI Director brief composer.
 */
object InspirationBriefBuilder {

    const val MAX_BRIEF_ASSETS: Int = 9

    val quickKeywordPresets: List<String> = listOf(
        "星见雅",
        "简",
        "艾莲",
        "朱鸢",
        "莱特",
        "耀嘉音",
    )

    fun extractSupportedShareUrl(rawText: String): String? {
        val trimmed = rawText.trim()
        if (trimmed.isEmpty()) return null
        return ShareLinkExtractor.extractSupportedVideoUrl(trimmed)
    }

    fun buildDirectorBriefPrompt(
        idea: InspirationIdea,
        customDirection: String,
        characters: String,
        extraNotes: String,
        selectedAssets: List<LibraryAsset>,
        assetRoleAnnotations: Map<String, String>,
    ): String = buildDirectorBriefPrompt(
        idea = idea,
        customDirection = customDirection,
        characters = characters,
        extraNotes = extraNotes,
        selectedAssets = selectedAssets,
        assetRoleAnnotations = assetRoleAnnotations,
        insights = emptyList(),
        sourceUrl = "",
    )

    fun buildDirectorBriefPrompt(
        idea: InspirationIdea,
        customDirection: String,
        characters: String,
        extraNotes: String,
        selectedAssets: List<LibraryAsset>,
        assetRoleAnnotations: Map<String, String>,
        insights: List<InspirationInsight>,
        sourceUrl: String,
    ): String {
        val sections = mutableListOf<String>()

        sections += "根据这份灵感制作简报，创作一条约 60 秒的原创《绝区零》小剧场。请先给出可确认的制作方案，沿用参考的叙事手法，并重新设计台词、镜头调度与结尾。"

        val trimmedCharacters = characters.trim()
        if (trimmedCharacters.isNotEmpty()) {
            sections += "【出演角色】\n$trimmedCharacters"
        }

        val trimmedDirection = customDirection.trim()
        if (trimmedDirection.isNotEmpty()) {
            sections += "【创作方向】\n$trimmedDirection"
        }

        val trimmedNotes = extraNotes.trim()
        if (trimmedNotes.isNotEmpty()) {
            sections += "【补充要求】\n$trimmedNotes"
        }

        val ideaLines = listOfNotNull(
            idea.title.trim().takeIf { it.isNotEmpty() }?.let { "选题：$it" },
            idea.premise.trim().takeIf { it.isNotEmpty() }?.let { "核心设定：$it" },
            idea.opening.trim().takeIf { it.isNotEmpty() }?.let { "前 3 秒开场：$it" },
            idea.interaction.trim().takeIf { it.isNotEmpty() }?.let { "中段互动：$it" },
            idea.ending.trim().takeIf { it.isNotEmpty() }?.let { "结尾收束：$it" },
            idea.borrow.trim().takeIf { it.isNotEmpty() }?.let { "借鉴手法：$it" },
        )
        if (ideaLines.isNotEmpty()) {
            sections += "【创意点子】\n${ideaLines.joinToString("\n")}"
        }

        if (selectedAssets.isNotEmpty()) {
            val assetLines = selectedAssets.map { asset ->
                val role = assetRoleAnnotations[asset.id]?.trim().orEmpty()
                when (asset.category) {
                    LibraryCategory.SCENE -> {
                        if (role.isNotEmpty()) {
                            "- [场景参考] ${asset.name}（用途：$role）"
                        } else {
                            "- [场景参考] ${asset.name}"
                        }
                    }

                    LibraryCategory.CHARACTER -> {
                        if (role.isNotEmpty()) {
                            "- [角色参考] ${asset.name} → 对应角色：$role"
                        } else {
                            "- [角色参考] ${asset.name}"
                        }
                    }
                }
            }
            sections += "【参考素材】\n${assetLines.joinToString("\n")}"
        }

        val insightLines = insights
            .take(2)
            .mapNotNull { insight ->
                val parts = listOfNotNull(
                    insight.at?.let { formatTimecode(it) },
                    insight.observation.trim().take(120).takeIf { it.isNotEmpty() },
                    insight.hypothesis.trim().take(140).takeIf { it.isNotEmpty() },
                )
                parts.takeIf { it.isNotEmpty() }?.joinToString(" · ")
            }
        if (insightLines.isNotEmpty()) {
            sections += "【参考洞察】\n${insightLines.joinToString("\n")}"
        }

        val trimmedSource = sourceUrl.trim()
        if (trimmedSource.isNotEmpty()) {
            sections += "【参考来源】\n$trimmedSource"
        }

        return sections.joinToString("\n\n")
    }

    fun formatTimecode(seconds: Double?): String {
        if (seconds == null || seconds.isNaN() || seconds.isInfinite() || seconds < 0.0) {
            return "--:--"
        }
        val whole = floor(seconds).toInt()
        val mins = whole / 60
        val secs = whole % 60
        return String.format(Locale.US, "%02d:%02d", mins, secs)
    }

    fun formatInterval(start: Double, end: Double): String =
        "${formatTimecode(start)} – ${formatTimecode(end)}"

    fun isReportPending(status: String?): Boolean =
        status == "queued" || status == "running"

    fun formatReportStatus(status: String): String = when (status) {
        "queued" -> "等待拆解"
        "running" -> "正在拆解"
        "completed" -> "已完成"
        "failed" -> "拆解失败"
        else -> status
    }

    fun formatReportStage(stage: String?, status: String): String = when (stage?.trim()) {
        "resolving" -> "正在读取视频链接"
        "downloading" -> "正在下载参考视频"
        "extracting" -> "正在提取画面和对白素材"
        "transcribing" -> "正在识别对白"
        "writing" -> "正在生成拆解报告"
        else -> formatReportStatus(status)
    }

    fun formatCoverageLabel(report: InspirationReportContent): String {
        val base = when (report.coverage) {
            "link_page" -> "链接网页资料"
            "link_transcript" -> "链接字幕拆解"
            "sampled_video" -> {
                val dur = report.duration?.let { " · ${formatTimecode(it)}" }.orEmpty()
                "DeepSeek 关键帧拆解$dur"
            }

            "video" -> {
                val audioPart = if (report.hasAudio) "音画拆解" else "画面拆解 · 无音轨"
                val dur = report.duration?.let { " · ${formatTimecode(it)}" }.orEmpty()
                "$audioPart$dur"
            }

            else -> "字幕稿拆解"
        }
        return if (report.sourceDownloaded) "已下载原片 · $base" else base
    }

    fun formatSpeechNote(report: InspirationReportContent): String? {
        if (report.coverage != "sampled_video") return null
        val speechNote = when (report.speechSource) {
            "embedded" -> "对白基于视频内嵌字幕。"
            "provided" -> "对白基于你填写的字幕稿。"
            "asr" -> "对白按音频片段对齐，时间为估计范围。"
            else -> if (!report.hasAudio) "原片没有音轨。" else ""
        }
        return "画面来自关键帧，镜头间的动作和对白请对照原片核验。$speechNote".trim()
    }
}
