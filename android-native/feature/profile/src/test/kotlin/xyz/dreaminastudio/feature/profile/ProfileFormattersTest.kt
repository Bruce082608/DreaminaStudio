package xyz.dreaminastudio.feature.profile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ProfileFormattersTest {

    @Test
    fun `normalizeRedeemCode trims whitespace uppercases and normalizes dashes`() {
        assertEquals("DS-AB12-CD34", ProfileFormatters.normalizeRedeemCode("  ds–ab12—cd34 "))
        assertEquals("DS-XYZ9-0011", ProfileFormatters.normalizeRedeemCode(" ds - xyz9 － 0011\n"))
        assertEquals("", ProfileFormatters.normalizeRedeemCode("   "))
    }

    @Test
    fun `isValidRedeemCode validates normalized prefix and length`() {
        assertTrue(ProfileFormatters.isValidRedeemCode("ds-1234-abcd"))
        assertTrue(ProfileFormatters.isValidRedeemCode("ABCDEF12"))
        assertFalse(ProfileFormatters.isValidRedeemCode("DS-"))
        assertFalse(ProfileFormatters.isValidRedeemCode("abc"))
        assertFalse(ProfileFormatters.isValidRedeemCode("   "))
    }

    @Test
    fun `formatSignedCredits and formatCredits format positive negative and zero balances`() {
        assertEquals("+500", ProfileFormatters.formatSignedCredits(500))
        assertEquals("+1,250", ProfileFormatters.formatSignedCredits(1250))
        assertEquals("-42", ProfileFormatters.formatSignedCredits(-42))
        assertEquals("-1,080", ProfileFormatters.formatSignedCredits(-1080))
        assertEquals("0", ProfileFormatters.formatSignedCredits(0))
        assertEquals("12,345", ProfileFormatters.formatCredits(12345))
    }

    @Test
    fun `transactionTypeLabel and price formatters return localized strings`() {
        assertEquals("兑换码充值", ProfileFormatters.transactionTypeLabel("redeem"))
        assertEquals("创作消耗", ProfileFormatters.transactionTypeLabel("consume"))
        assertEquals("任务退还", ProfileFormatters.transactionTypeLabel("refund"))
        assertEquals("套餐充值", ProfileFormatters.transactionTypeLabel("recharge"))
        assertEquals("首单体验", ProfileFormatters.transactionTypeLabel("first_trial"))

        assertEquals("99", ProfileFormatters.formatPriceCny(99.0))
        assertEquals("19.9", ProfileFormatters.formatPriceCny(19.90))
        assertEquals("9.9", ProfileFormatters.formatFenToYuan(990))
    }

    @Test
    fun `formatBytes formats B KB MB and GB accurately`() {
        assertEquals("0 B", ProfileFormatters.formatBytes(0L))
        assertEquals("512 B", ProfileFormatters.formatBytes(512L))
        assertEquals("256 KB", ProfileFormatters.formatBytes(256L * 1024L))
        assertEquals("5.0 MB", ProfileFormatters.formatBytes(5L * 1024L * 1024L))
        assertEquals("1.50 GB", ProfileFormatters.formatBytes((1.5 * 1024.0 * 1024.0 * 1024.0).toLong()))
    }

    @Test
    fun `formatRelativeTime returns Chinese relative buckets`() {
        val nowMillis = 1_700_000_000_000L
        val nowSec = nowMillis / 1000.0
        assertEquals("刚刚", ProfileFormatters.formatRelativeTime(nowSec - 20.0, nowMillis))
        assertEquals("5 分钟前", ProfileFormatters.formatRelativeTime(nowSec - 300.0, nowMillis))
        assertEquals("3 小时前", ProfileFormatters.formatRelativeTime(nowSec - 3 * 3600.0, nowMillis))
        assertEquals("2 天前", ProfileFormatters.formatRelativeTime(nowSec - 2 * 86400.0, nowMillis))
    }

    @Test
    fun `formatUserAgent and roleLabel identify devices and roles cleanly`() {
        assertEquals("Dreamina Android 原生客户端", ProfileFormatters.formatUserAgent("okhttp/4.12.0"))
        assertEquals(
            "macOS 桌面端 · Chrome",
            ProfileFormatters.formatUserAgent("Mozilla/5.0 (Macintosh; Intel Mac OS X) Chrome/124.0.0.0"),
        )
        assertEquals("2FA 验证", ProfileFormatters.loginMethodLabel("totp"))
        assertEquals("超级管理员", ProfileFormatters.roleLabel("super_admin"))
        assertEquals("创作者", ProfileFormatters.roleLabel("user"))
    }
}
