package xyz.dreaminastudio.core.designsystem

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.dp

/** Only transform the rendered layer; keep the final layout and input position stable. */
fun Modifier.studioEntrance(delayMillis: Int = 0): Modifier = composed {
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val progress = remember { Animatable(if (motion) 0f else 1f) }
    LaunchedEffect(motion) {
        if (motion) {
            progress.animateTo(1f, tween(380, delayMillis, LinearOutSlowInEasing))
        } else {
            progress.snapTo(1f)
        }
    }
    if (!motion) return@composed this
    graphicsLayer {
        val t = progress.value
        alpha = (t * 1.32f).coerceAtMost(1f)
        translationY = (1f - t) * 18.dp.toPx()
    }
}

/** One short highlight per meaningful change, never on initial composition. */
fun Modifier.studioPulse(value: Any?): Modifier = composed {
    if (!DreaminaTheme.appearance.enableMotionEffects) return@composed this
    var previous by remember { mutableStateOf(value) }
    val scale = remember { Animatable(1f) }
    LaunchedEffect(value) {
        if (previous != value) {
            previous = value
            scale.animateTo(1.055f, tween(100, easing = FastOutSlowInEasing))
            scale.animateTo(1f, tween(220, easing = LinearOutSlowInEasing))
        }
    }
    graphicsLayer { scaleX = scale.value; scaleY = scale.value }
}

/** Animate just the destination: outgoing editors, video players and effects dispose immediately. */
fun Modifier.studioPage(index: Int): Modifier = composed {
    val enabled = DreaminaTheme.appearance.enableMotionEffects
    val offset = remember { Animatable(0f) }
    var last by remember { mutableStateOf(index) }
    LaunchedEffect(index, enabled) {
        val direction = index.compareTo(last)
        last = index
        if (enabled && direction != 0) {
            offset.snapTo(direction.toFloat())
            offset.animateTo(0f, tween(280, easing = LinearOutSlowInEasing))
        } else offset.snapTo(0f)
    }
    if (!enabled) return@composed this
    graphicsLayer {
        val distance = kotlin.math.abs(offset.value)
        alpha = 1f - 0.58f * distance
        translationX = offset.value * 34.dp.toPx()
        scaleX = 1f - distance * 0.018f
        scaleY = scaleX
    }
}

internal fun Modifier.readyHighlight(ready: Boolean): Modifier = composed {
    if (!ready || !DreaminaTheme.appearance.enableMotionEffects) return@composed this
    val sweep = remember { Animatable(0f) }
    LaunchedEffect(Unit) { sweep.animateTo(1f, tween(620, delayMillis = 180)) }
    drawWithContent {
        drawContent()
        val p = sweep.value
        if (p > 0f && p < 1f) {
            val center = size.width * (1.8f * p - 0.4f)
            val halfWidth = size.width * 0.28f
            drawRoundRect(
                brush = Brush.linearGradient(
                    listOf(Color.Transparent, Color.White.copy(alpha = 0.23f), Color.Transparent),
                    start = Offset(center - halfWidth, 0f), end = Offset(center + halfWidth, size.height * 0.5f),
                ),
                cornerRadius = androidx.compose.ui.geometry.CornerRadius(14.dp.toPx()),
            )
        }
    }
}
