package xyz.dreaminastudio.feature.auth

import androidx.compose.ui.res.stringResource
import xyz.dreaminastudio.core.designsystem.R as DesignR
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Camera
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.BiasAlignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.studioEntrance
import kotlin.math.PI
import kotlin.math.sin

@Composable
internal fun AuthScene(
    mode: AuthMode,
    scroll: ScrollState,
    editing: Boolean,
    modifier: Modifier = Modifier,
) {
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val register = mode == AuthMode.REGISTER
    var paused by rememberSaveable { mutableStateOf(false) }
    val phase = remember { Animatable(0f) }
    val dissolve by animateFloatAsState(
        targetValue = if (register) 1f else 0f,
        animationSpec = if (motion) tween(480) else snap(),
        label = "sceneDissolve",
    )
    // Keep the current phase across pauses. Draw and layer callbacks read the clock, not the form.
    LaunchedEffect(motion, paused, editing) {
        if (!motion || paused || editing || !android.animation.ValueAnimator.areAnimatorsEnabled()) return@LaunchedEffect
        while (currentCoroutineContext().isActive) {
            val duration = (18000 * (1f - phase.value)).toInt().coerceAtLeast(1)
            phase.animateTo(1f, tween(duration, easing = LinearEasing))
            phase.snapTo(0f)
            if (!android.animation.ValueAnimator.areAnimatorsEnabled()) break
        }
    }
    Box(modifier.clipToBounds().background(Color(0xFF101821))) {
        // Both images are local. Only the incoming layer is translucent during the dissolve.
        for (forest in listOf(false, true)) {
            Image(
                painter = painterResource(if (forest) R.drawable.jade_forest else R.drawable.sky_whale),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                alignment = if (forest) BiasAlignment(0.16f, 0f) else BiasAlignment(0.78f, 0f),
                modifier = Modifier.fillMaxSize().graphicsLayer {
                    val wave = if (motion) sin(phase.value * 2.0 * PI).toFloat() else 0f
                    val zoom = 1.055f + wave * 0.032f + (if (forest) 1f - dissolve else dissolve) * 0.075f
                    scaleX = zoom
                    scaleY = zoom
                    translationX = wave * size.width * 0.011f
                    translationY = if (motion) (scroll.value * 0.24f).coerceAtMost(size.height * 0.25f) else 0f
                    alpha = if (forest) dissolve else if (dissolve == 1f) 0f else 1f
                },
            )
        }
        Box(Modifier.fillMaxSize().background(Brush.verticalGradient(
            0f to Color(0xB007101A), 0.38f to Color.Transparent,
            0.56f to Color.Transparent, 1f to Color(0xED06121F),
        )))
        if (motion) {
            Canvas(Modifier.fillMaxSize()) {
                val t = phase.value
                for (i in 0 until 32) {
                    val p = (t * (2 + i % 3) + i * 0.618034f) % 1f
                    val x = ((i * 0.382f + p * 0.09f) % 1f) * size.width
                    val y = (0.9f - p * 0.73f) * size.height
                    drawLine(
                        color = Color(0xFFFFE5AC),
                        start = Offset(x, y), end = Offset(x + 0.8.dp.toPx(), y - (1 + i % 3).dp.toPx()),
                        strokeWidth = (if (i % 4 == 0) 1.6.dp else 0.85.dp).toPx(), cap = StrokeCap.Round,
                        alpha = sin(p * PI).toFloat().coerceIn(0f, 1f) * 0.8f,
                    )
                }
            }
        }
        Row(
            modifier = Modifier.statusBarsPadding().fillMaxWidth().padding(start = 24.dp, end = 14.dp, top = 6.dp)
                .studioEntrance(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            Icon(Icons.Rounded.Camera, null, Modifier.size(27.dp).graphicsLayer { rotationZ = dissolve * 90f }, tint = Color.White)
            Text(stringResource(DesignR.string.product_name), Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, color = Color.White)
            if (motion) {
                IconButton(onClick = { paused = !paused }) {
                    Icon(
                        if (paused) Icons.Rounded.PlayArrow else Icons.Rounded.Pause,
                        if (paused) "播放背景动画" else "暂停背景动画",
                        Modifier.size(34.dp).background(Color.Black.copy(alpha = 0.36f), CircleShape).padding(8.dp),
                        tint = Color.White,
                    )
                }
            }
        }
        AnimatedContent(
            targetState = register,
            modifier = Modifier.align(Alignment.BottomStart).padding(start = 24.dp, bottom = 54.dp).studioEntrance(70),
            transitionSpec = {
                val sign = if (targetState) 1 else -1
                val duration = if (motion) 320 else 0
                (fadeIn(tween(duration)) + slideInHorizontally(tween(duration)) { sign * it / 3 }) togetherWith
                    (fadeOut(tween(duration / 2)) + slideOutHorizontally(tween(duration)) { -sign * it / 3 })
            }, label = "sceneTitle",
        ) { signingUp ->
            Text(
                if (signingUp) "创建账号" else if (mode == AuthMode.RESET) "找回密码" else "欢迎回来",
                color = Color.White, style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold,
            )
        }
        Box(Modifier.align(Alignment.BottomStart).padding(start = 24.dp, bottom = 41.dp)
            .size(42.dp, 3.dp).graphicsLayer { scaleX = 1f + dissolve * 0.55f; translationX = size.width * dissolve * 0.275f }
            .background(Color(0xFFFFD58B), CircleShape))
        Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(24.dp)
            .background(DreaminaTheme.colors.surface.copy(alpha = 1f), RoundedCornerShape(topStart = 26.dp, topEnd = 26.dp)))
    }
}
