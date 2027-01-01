package xyz.dreaminastudio.feature.director

import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.MotionDurationScale
import kotlin.math.exp
import kotlin.math.max
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.first
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.DirectorUiMessage

/**
 * Keeps the end of a growing conversation in view by gliding after it, and lets go as soon as the
 * reader scrolls away.
 */
@Stable
internal class FollowEnd(private val list: LazyListState) {
    var atEnd by mutableStateOf(true)
        internal set

    fun stop() {
        atEnd = false
    }

    /** Back to the newest message, and along with it again. */
    suspend fun resume() {
        val last = list.layoutInfo.totalItemsCount - 1
        // From far away, start close enough for the way down to stay short.
        if (last - (list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: last) > 2) list.scrollToItem(last - 1)
        atEnd = true
    }

    /** How far the end of the last message is below the window, or null when it isn't laid out. */
    internal fun below(): Float? {
        val info = list.layoutInfo
        if (info.totalItemsCount == 0) return 0f
        val last = info.visibleItemsInfo.lastOrNull() ?: return 0f
        if (last.index != info.totalItemsCount - 1) return null
        return (last.offset + last.size + info.afterContentPadding - info.viewportEndOffset).toFloat()
    }

    internal companion object {
        const val PastTheEnd = 100_000
        const val Close = 48f
    }
}

@Composable
internal fun rememberFollowEnd(list: LazyListState, messages: List<DirectorUiMessage>, loading: Boolean): FollowEnd {
    val follow = remember(list) { FollowEnd(list) }
    val motion = DreaminaTheme.motion
    val dragged by list.interactionSource.collectIsDraggedAsState()
    LaunchedEffect(follow, dragged) {
        if (dragged) {
            follow.stop()
        } else if (!follow.atEnd) {
            // The finger is gone: once the list comes to rest at the end, follow again.
            snapshotFlow { list.isScrollInProgress }.first { !it }
            snapshotFlow { follow.below()?.let { it < FollowEnd.Close } == true && !list.isScrollInProgress }.first { it }
            follow.atEnd = true
        }
    }
    // One's own message is always shown.
    val sent = messages.count { it.role == "user" }
    val seen = remember { intArrayOf(sent) }
    LaunchedEffect(sent) {
        if (sent == seen[0] + 1) follow.atEnd = true
        seen[0] = sent
    }
    // A conversation opens at its end; only what comes after that is followed in view.
    val placed = remember { booleanArrayOf(false) }
    if (loading) {
        placed[0] = false
        follow.atEnd = true
    }
    LaunchedEffect(follow, follow.atEnd, motion) {
        if (!follow.atEnd) return@LaunchedEffect
        val slow = systemSlowness()
        var before = 0L
        while (true) {
            val info = list.layoutInfo
            val away = info.totalItemsCount - 1 - (info.visibleItemsInfo.lastOrNull()?.index ?: 0)
            // The last message isn't laid out yet: head for it, and measure again on the way.
            val gap = follow.below() ?: info.viewportSize.height.toFloat()
            when {
                away > 0 && (!placed[0] || away > 3) -> {
                    list.scrollToItem(info.totalItemsCount - 1, FollowEnd.PastTheEnd)
                    before = 0L
                }
                gap > 0.5f -> {
                    val now = withFrameNanos { it }
                    val seconds = (if (before == 0L) 1f / 60f else ((now - before) / 1e9f).coerceIn(0f, 0.05f)) / slow
                    before = now
                    // Close the gap by the same share in the same time, whatever the frame rate.
                    val share = if (motion.on && placed[0]) 1f - exp(-11f * seconds) else 1f
                    list.dispatchRawDelta(max(gap * share, minOf(gap, 1f)))
                }
                else -> {
                    if (list.layoutInfo.totalItemsCount > 0) placed[0] = true
                    before = 0L
                    snapshotFlow { follow.below() }.first { it == null || it > 0.5f }
                }
            }
        }
    }
    return follow
}

/**
 * How much of a growing text to show. Replies arrive in uneven chunks; this lets them out at an
 * even pace that never falls far behind. A text that was already complete shows at once.
 */
@Composable
internal fun rememberFlowingLength(text: String, streaming: Boolean): Int {
    val motion = DreaminaTheme.motion
    var shown by rememberSaveable { mutableStateOf(if (streaming) 0 else text.length) }
    val latest = remember { mutableStateOf(text) }
    latest.value = text
    val on = motion.on && (streaming || shown < text.length)
    LaunchedEffect(on) {
        if (!on) {
            shown = latest.value.length
            return@LaunchedEffect
        }
        val slow = systemSlowness()
        var at = shown.toFloat()
        var before = withFrameNanos { it }
        while (true) {
            val left = latest.value.length - at
            if (left <= 0f) {
                at = latest.value.length.toFloat()
                shown = latest.value.length
                snapshotFlow { latest.value.length }.first { it != shown }
                before = withFrameNanos { it }
                continue
            }
            val now = withFrameNanos { it }
            val seconds = ((now - before) / 1e9f).coerceIn(0f, 0.05f) / slow
            before = now
            at += max(left * 5.5f, 24f) * seconds
            shown = at.toInt().coerceAtMost(latest.value.length)
        }
    }
    return if (on) shown.coerceAtMost(text.length) else text.length
}

/** The animator speed from the system's developer settings, which these two loops follow like any other animation. */
private suspend fun systemSlowness(): Float =
    (currentCoroutineContext()[MotionDurationScale]?.scaleFactor ?: 1f).coerceAtLeast(0.05f)
