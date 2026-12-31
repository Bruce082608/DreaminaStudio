package xyz.dreaminastudio.feature.profile

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import java.text.NumberFormat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs

/**
 * Pure formatting and normalization helpers for Profile, Credits, Notifications, and Devices.
 */
object ProfileFormatters {

    private val fullDateFormatter = ThreadLocal.withInitial {
        SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA)
    }

    private val shortDateFormatter = ThreadLocal.withInitial {
        SimpleDateFormat("MM-dd HH:mm", Locale.CHINA)
    }

    fun normalizeRedeemCode(raw: String): String {
        if (raw.isBlank()) return ""
        return raw
            .trim()
            .replace('–', '-')
            .replace('—', '-')
            .replace('－', '-')
            .replace(Regex("\\s+"), "")
            .uppercase(Locale.US)
    }

    fun isValidRedeemCode(raw: String): Boolean {
        val normalized = normalizeRedeemCode(raw)
        if (normalized.length < 4) return false
        return Regex("^DS-[A-Z0-9-]{2,}$").matches(normalized) ||
            Regex("^[A-Z0-9-]{6,}$").matches(normalized)
    }

    fun formatCredits(amount: Int): String =
        NumberFormat.getIntegerInstance(Locale.US).format(amount)

    fun formatSignedCredits(amount: Int): String = when {
        amount > 0 -> "+${formatCredits(amount)}"
        amount < 0 -> "-${formatCredits(abs(amount))}"
        else -> "0"
    }

    fun transactionTypeLabel(type: String): String =
        when (type.trim().lowercase(Locale.US)) {
            "recharge" -> "套餐充值"
            "redeem", "code_redeem" -> "兑换码充值"
            "first_trial", "trial" -> "首单体验"
            "bonus", "gift", "grant" -> "系统赠礼"
            "consume", "spend", "generation", "deduct" -> "创作消耗"
            "refund", "rollback" -> "任务退还"
            "admin_adjust", "adjust" -> "管理员调整"
            else -> type.ifBlank { "积分变动" }
        }

    fun formatPriceCny(priceCny: Double): String {
        val rounded = (priceCny * 100.0).toLong()
        return if (rounded % 100L == 0L) {
            String.format(Locale.US, "%.0f", priceCny)
        } else {
            String.format(Locale.US, "%.2f", priceCny).trimEnd('0').trimEnd('.')
        }
    }

    fun formatFenToYuan(priceFen: Int): String = formatPriceCny(priceFen / 100.0)

    fun formatBytes(bytes: Long): String {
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

    fun formatDateTime(epochSeconds: Double): String {
        if (epochSeconds <= 0.0) return "--"
        val millis = (epochSeconds * 1000.0).toLong()
        return fullDateFormatter.get()?.format(Date(millis)) ?: "--"
    }

    fun formatShortDateTime(epochSeconds: Double): String {
        if (epochSeconds <= 0.0) return "--"
        val millis = (epochSeconds * 1000.0).toLong()
        return shortDateFormatter.get()?.format(Date(millis)) ?: "--"
    }

    fun formatRelativeTime(
        epochSeconds: Double,
        nowMillis: Long = System.currentTimeMillis(),
    ): String {
        if (epochSeconds <= 0.0) return "刚刚"
        val targetMillis = (epochSeconds * 1000.0).toLong()
        val diffSeconds = ((nowMillis - targetMillis) / 1000L).coerceAtLeast(0L)
        return when {
            diffSeconds < 60L -> "刚刚"
            diffSeconds < 3600L -> "${diffSeconds / 60L} 分钟前"
            diffSeconds < 86400L -> "${diffSeconds / 3600L} 小时前"
            diffSeconds < 7L * 86400L -> "${diffSeconds / 86400L} 天前"
            else -> formatShortDateTime(epochSeconds)
        }
    }

    fun roleLabel(role: String): String = when (role.trim().lowercase(Locale.US)) {
        "super_admin" -> "超级管理员"
        "admin" -> "管理员"
        else -> "创作者"
    }

    fun loginMethodLabel(method: String): String = when (method.trim().lowercase(Locale.US)) {
        "password" -> "密码登录"
        "totp", "mfa", "password_totp" -> "2FA 验证"
        "register" -> "注册登录"
        "refresh" -> "会话续期"
        "oauth" -> "第三方授权"
        else -> method.ifBlank { "常规登录" }
    }

    fun formatUserAgent(userAgent: String): String {
        val raw = userAgent.trim()
        if (raw.isEmpty()) return "未知设备"
        val lower = raw.lowercase(Locale.US)
        val platform = when {
            "dreamina" in lower && "android" in lower -> "Dreamina Android 客户端"
            "okhttp" in lower -> "Dreamina Android 原生客户端"
            "android" in lower -> "Android 设备"
            "iphone" in lower -> "iPhone"
            "ipad" in lower -> "iPad"
            "macintosh" in lower || "mac os" in lower -> "macOS 桌面端"
            "windows" in lower -> "Windows 桌面端"
            "linux" in lower -> "Linux 设备"
            else -> "其他终端"
        }
        val browser = when {
            "dreamina" in lower || "okhttp" in lower -> ""
            "edg/" in lower -> "Edge"
            "chrome/" in lower -> "Chrome"
            "safari/" in lower && "chrome/" !in lower -> "Safari"
            "firefox/" in lower -> "Firefox"
            else -> ""
        }
        return if (browser.isNotEmpty()) "$platform · $browser" else platform
    }
}

internal fun copyToClipboard(context: Context, label: String, text: String): Boolean {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return false
    manager.setPrimaryClip(ClipData.newPlainText(label, text))
    return true
}

internal fun openExternalUrl(context: Context, url: String): Boolean {
    val trimmed = url.trim()
    if (trimmed.isEmpty()) return false
    val uri = runCatching { Uri.parse(trimmed) }.getOrNull() ?: return false
    return try {
        CustomTabsIntent.Builder()
            .setShowTitle(true)
            .build()
            .launchUrl(context, uri)
        true
    } catch (_: Exception) {
        val fallback = Intent(Intent.ACTION_VIEW, uri).apply {
            if (context !is android.app.Activity) {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        }
        runCatching {
            context.startActivity(fallback)
            true
        }.getOrDefault(false)
    }
}
