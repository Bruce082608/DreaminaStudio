package xyz.dreaminastudio.core.model

import java.math.BigDecimal
import java.math.RoundingMode
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min

data class ComputedContextUsage(
    val used: Int,
    val max: Int,
    val window: Int,
    val reserved: Int,
    val percent: Double,
    val calibrated: Boolean,
    val samples: Int,
    val omittedTurns: Int,
)

/**
 * Estimates draft token consumption and formats context window usage.
 * Mirrors `src/utils/studioContext.js`.
 */
object StudioContextEstimator {

    fun estimateDraftTokens(text: String): Int {
        if (text.isEmpty()) return 0
        val totalCodePoints = text.codePointCount(0, text.length)
        var nonAscii = 0
        var offset = 0
        while (offset < text.length) {
            val codePoint = text.codePointAt(offset)
            if (codePoint > 127) {
                nonAscii += 1
            }
            offset += Character.charCount(codePoint)
        }
        val ascii = totalCodePoints - nonAscii
        return ceil(nonAscii * 1.5 + ascii * 0.3).toInt()
    }

    fun computeComposerContext(
        usage: DirectorContextUsage?,
        draftText: String,
    ): ComputedContextUsage? {
        if (usage == null || usage.maxTokens <= 0) return null
        val scale = if (usage.scale > 0.0) usage.scale else 1.0
        val draftTokens = ceil(estimateDraftTokens(draftText) * scale).toInt()
        val used = max(0, usage.usedTokens) + draftTokens
        val maxTokens = usage.maxTokens
        val percent = min(100.0, used.toDouble() / maxTokens.toDouble() * 100.0)
        return ComputedContextUsage(
            used = used,
            max = maxTokens,
            window = max(0, usage.windowTokens),
            reserved = max(0, usage.reservedTokens),
            percent = percent,
            calibrated = usage.calibrated,
            samples = max(0, usage.calibrationSamples),
            omittedTurns = max(0, usage.omittedTurns),
        )
    }

    fun formatCompactTokens(value: Int): String {
        val absValue = kotlin.math.abs(value.toLong())
        val sign = if (value < 0) "-" else ""
        if (absValue < 1_000L) {
            return "$sign$absValue"
        }
        val units = listOf(
            1_000_000_000L to "B",
            1_000_000L to "M",
            1_000L to "K",
        )
        for (index in units.indices) {
            val (divisor, suffix) = units[index]
            if (absValue >= divisor) {
                val scaled = BigDecimal.valueOf(absValue)
                    .divide(BigDecimal.valueOf(divisor), 1, RoundingMode.HALF_UP)
                // Handle rounding up across unit boundary (e.g. 999,950 -> 1000.0K -> 1M)
                if (scaled >= BigDecimal(1000) && index > 0) {
                    val (nextDivisor, nextSuffix) = units[index - 1]
                    val nextScaled = BigDecimal.valueOf(absValue)
                        .divide(BigDecimal.valueOf(nextDivisor), 1, RoundingMode.HALF_UP)
                    return sign + stripTrailingZero(nextScaled) + nextSuffix
                }
                return sign + stripTrailingZero(scaled) + suffix
            }
        }
        return "$sign$absValue"
    }

    private fun stripTrailingZero(number: BigDecimal): String {
        val stripped = number.stripTrailingZeros()
        return if (stripped.scale() <= 0) {
            stripped.toPlainString()
        } else {
            stripped.toPlainString()
        }
    }
}
