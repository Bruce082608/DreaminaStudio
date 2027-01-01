package xyz.dreaminastudio.feature.tasks

import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.ServerConfig
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class ViewerMediaItem(
    val url: String,
    val isVideo: Boolean,
    val filename: String,
    val mimeType: String,
)

object TasksFormatters {

    private val dateFormatter = ThreadLocal.withInitial {
        SimpleDateFormat("MM-dd HH:mm", Locale.CHINA)
    }

    private val fullDateFormatter = ThreadLocal.withInitial {
        SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.CHINA)
    }

    fun isVideoRun(run: AgentRun): Boolean {
        return !run.mediaType.equals("image", ignoreCase = true) &&
            CreationEngine.taskMediaKind(run.taskType) != MediaKind.IMAGE
    }

    fun isVideoUrl(url: String, defaultVideo: Boolean): Boolean {
        val clean = url.substringBefore('?').lowercase(Locale.US)
        return when {
            clean.endsWith(".mp4") || clean.endsWith(".mov") || clean.endsWith(".webm") || clean.endsWith(".m4v") -> true
            clean.endsWith(".png") || clean.endsWith(".jpg") || clean.endsWith(".jpeg") || clean.endsWith(".webp") || clean.endsWith(".gif") -> false
            else -> defaultVideo
        }
    }

    fun resolvePreviewUrl(run: AgentRun, serverConfig: ServerConfig): String? {
        val raw = run.previewUrl?.takeIf { it.isNotBlank() }
            ?: CreationEngine.resolveOriginalMediaUrl(run)?.takeUnless { isVideoUrl(it, isVideoRun(run)) }
            ?: return null
        return serverConfig.resolveUrl(raw).takeIf { it.isNotBlank() }
    }

    fun resolveViewerItems(run: AgentRun, serverConfig: ServerConfig): List<ViewerMediaItem> {
        val defaultVideo = isVideoRun(run)
        val rawUrls = CreationEngine.resolveAllMediaUrls(run)
        val fallback = if (rawUrls.isEmpty()) {
            listOfNotNull(CreationEngine.resolvePrimaryPreviewUrl(run))
        } else {
            rawUrls
        }
        return fallback.mapIndexedNotNull { index, raw ->
            val resolved = serverConfig.resolveUrl(raw)
            if (resolved.isBlank()) return@mapIndexedNotNull null
            val isVideo = isVideoUrl(resolved, defaultVideo)
            val ext = inferExtension(resolved, isVideo)
            val safeId = run.id.takeLast(8).ifBlank { "media" }
            val filename = if (fallback.size > 1) {
                "dreamina_${safeId}_${index + 1}.$ext"
            } else {
                "dreamina_${safeId}.$ext"
            }
            val mimeType = when (ext) {
                "mp4" -> "video/mp4"
                "mov" -> "video/quicktime"
                "webm" -> "video/webm"
                "png" -> "image/png"
                "webp" -> "image/webp"
                "jpg", "jpeg" -> "image/jpeg"
                else -> if (isVideo) "video/mp4" else "image/png"
            }
            ViewerMediaItem(
                url = resolved,
                isVideo = isVideo,
                filename = filename,
                mimeType = mimeType,
            )
        }
    }

    private fun inferExtension(url: String, isVideo: Boolean): String {
        val path = url.substringBefore('?').lowercase(Locale.US)
        return when {
            path.endsWith(".mp4") -> "mp4"
            path.endsWith(".mov") -> "mov"
            path.endsWith(".webm") -> "webm"
            path.endsWith(".png") -> "png"
            path.endsWith(".jpg") || path.endsWith(".jpeg") -> "jpg"
            path.endsWith(".webp") -> "webp"
            isVideo -> "mp4"
            else -> "png"
        }
    }

    fun parseCardAspectRatio(run: AgentRun): Float {
        val w = run.width
        val h = run.height
        if (w != null && h != null && w > 0 && h > 0) {
            return (w.toFloat() / h.toFloat()).coerceIn(0.54f, 1.85f)
        }
        val parts = run.ratio.trim().split(":")
        if (parts.size == 2) {
            val rw = parts[0].trim().toFloatOrNull()
            val rh = parts[1].trim().toFloatOrNull()
            if (rw != null && rh != null && rw > 0f && rh > 0f) {
                return (rw / rh).coerceIn(0.54f, 1.85f)
            }
        }
        return if (isVideoRun(run)) 1.33f else 0.8f
    }

    fun stageLabel(run: AgentRun): String = when (run.stage.lowercase(Locale.US)) {
        "queued" -> "排队中"
        "planning" -> "规划分镜中"
        "generating" -> "生成渲染中"
        "reconciling" -> "状态校准中"
        "result_ready" -> "成片整理中"
        "completed" -> "已完成"
        "failed" -> "生成失败"
        "cancelled" -> "已取消"
        else -> when (run.status.lowercase(Locale.US)) {
            "queued" -> "排队中"
            "generating" -> "生成中"
            "reconciling" -> "校准中"
            "completed" -> "已完成"
            "failed" -> "失败"
            "cancelled" -> "已取消"
            else -> run.status.ifBlank { "处理中" }
        }
    }

    fun queuePositionText(run: AgentRun): String? {
        val official = run.officialQueue
        val local = run.queue
        val pos = official?.position ?: local?.position
        val ahead = official?.tasksAhead ?: local?.tasksAhead
        return when {
            pos != null && pos > 0 -> "排队第 $pos 位"
            ahead != null && ahead > 0 -> "前方 $ahead 个任务"
            else -> null
        }
    }

    fun runTitle(run: AgentRun): String {
        val prompt = run.idea.trim()
        if (prompt.isNotEmpty()) return prompt
        val firstScene = run.scenes.firstOrNull { it.title.isNotBlank() || it.prompt.isNotBlank() }
        if (firstScene != null) {
            return firstScene.title.ifBlank { firstScene.prompt }
        }
        return CreationEngine.taskLabel(run.taskType)
    }

    fun modelBadgeLabel(contract: CreationContract, run: AgentRun): String {
        if (run.jimengModel.isBlank()) {
            return CreationEngine.taskLabel(run.taskType)
        }
        return CreationEngine.modelMenuLabel(contract, run.taskType, run.jimengModel)
    }

    fun formatRelativeTime(epochSeconds: Double): String {
        if (epochSeconds <= 0.0) return ""
        val diffSeconds = ((System.currentTimeMillis() / 1000.0) - epochSeconds).toLong()
        return when {
            diffSeconds < 60L -> "刚刚"
            diffSeconds < 3600L -> "${diffSeconds / 60L} 分钟前"
            diffSeconds < 86400L -> "${diffSeconds / 3600L} 小时前"
            diffSeconds < 7L * 86400L -> "${diffSeconds / 86400L} 天前"
            else -> dateFormatter.get()?.format(Date((epochSeconds * 1000.0).toLong())).orEmpty()
        }
    }

    fun formatFullTime(epochSeconds: Double): String {
        if (epochSeconds <= 0.0) return "-"
        return fullDateFormatter.get()?.format(Date((epochSeconds * 1000.0).toLong())).orEmpty()
    }

    fun mediaCount(run: AgentRun): Int {
        val urls = CreationEngine.resolveAllMediaUrls(run)
        return urls.size
    }
}
