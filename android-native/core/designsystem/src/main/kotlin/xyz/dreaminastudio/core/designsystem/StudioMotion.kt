package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.dp

/** Fades in the destination only: outgoing editors, video players and effects dispose immediately. */
fun Modifier.studioPage(index: Int): Modifier = composed {
    if (!DreaminaTheme.appearance.enableMotionEffects) return@composed this
    val shown = remember { Animatable(1f) }
    var last by remember { mutableStateOf(index) }
    LaunchedEffect(index) {
        if (index != last) {
            last = index
            shown.snapTo(0.35f)
            shown.animateTo(1f, tween(180, easing = LinearOutSlowInEasing))
        }
    }
    graphicsLayer { alpha = shown.value }
}
