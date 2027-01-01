package xyz.dreaminastudio.core.updater

import java.util.Locale
import xyz.dreaminastudio.core.model.AndroidReleaseCheckResponse

const val DEFAULT_RESUME_CHECK_COOLDOWN_MS = 180_000L

/**
 * Pure JVM policy helpers for automatic app update checks, prompt filtering,
 * and human-readable package size formatting.
 */
object UpdateCheckPolicy {

    fun shouldAutoCheckOnResume(
        lastCheckAtMs: Long,
        nowMs: Long,
        cooldownMs: Long = DEFAULT_RESUME_CHECK_COOLDOWN_MS,
    ): Boolean {
        if (lastCheckAtMs <= 0L) return true
        if (nowMs < lastCheckAtMs) return false
        return (nowMs - lastCheckAtMs) >= cooldownMs
    }

    fun shouldPromptUpdate(
        response: AndroidReleaseCheckResponse,
        skippedVersionCode: Int,
        snoozedVersionCode: Int,
    ): Boolean {
        val latest = response.latest ?: return false
        if (!response.hasUpdate) return false
        if (response.mustUpdate) return true
        return latest.versionCode != skippedVersionCode &&
            latest.versionCode != snoozedVersionCode
    }

    fun formatUpdateSize(bytes: Long): String {
        if (bytes <= 0L) return "0 B"
        val kb = bytes / 1024.0
        val mb = kb / 1024.0
        val gb = mb / 1024.0
        return when {
            gb >= 1.0 -> String.format(Locale.US, "%.2f GB", gb)
            mb >= 1.0 -> String.format(Locale.US, "%.1f MB", mb)
            kb >= 1.0 -> String.format(Locale.US, "%.0f KB", kb)
            else -> "$bytes B"
        }
    }
}

fun shouldAutoCheckOnResume(
    lastCheckAtMs: Long,
    nowMs: Long,
    cooldownMs: Long = DEFAULT_RESUME_CHECK_COOLDOWN_MS,
): Boolean = UpdateCheckPolicy.shouldAutoCheckOnResume(lastCheckAtMs, nowMs, cooldownMs)

fun shouldPromptUpdate(
    response: AndroidReleaseCheckResponse,
    skippedVersionCode: Int,
    snoozedVersionCode: Int,
): Boolean = UpdateCheckPolicy.shouldPromptUpdate(response, skippedVersionCode, snoozedVersionCode)

fun formatUpdateSize(bytes: Long): String = UpdateCheckPolicy.formatUpdateSize(bytes)
