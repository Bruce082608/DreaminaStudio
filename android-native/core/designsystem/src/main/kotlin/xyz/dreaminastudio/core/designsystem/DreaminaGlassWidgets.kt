package xyz.dreaminastudio.core.designsystem

import android.os.Build
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil3.compose.AsyncImage
import coil3.compose.AsyncImagePainter
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.WallpaperPreset

@Composable
fun DreaminaAmbientBackdrop(
    appearance: AppearanceSettings,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors

    when (appearance.wallpaperPreset) {
        WallpaperPreset.PURE_MINIMAL -> {
            Box(modifier = modifier.background(colors.bg))
        }

        WallpaperPreset.AURORA_LIGHT -> {
            AuroraBackdropLayer(
                colors = colors,
                animateMotion = appearance.enableMotionEffects,
                modifier = modifier,
            )
        }

        WallpaperPreset.CINEMA_HERO -> {
            val blurMod = wallpaperBlurModifier(appearance.wallpaperBlurDp)
            Box(modifier = modifier.background(colors.bg)) {
                Image(
                    painter = painterResource(id = R.drawable.bg_home_hero),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .fillMaxSize()
                        .then(blurMod),
                )
                WallpaperHarmonizedVeil(colors = colors, modifier = Modifier.fillMaxSize())
            }
        }

        WallpaperPreset.CUSTOM -> {
            val uri = appearance.customWallpaperUri.trim()
            if (uri.isEmpty()) {
                AuroraBackdropLayer(
                    colors = colors,
                    animateMotion = appearance.enableMotionEffects,
                    modifier = modifier,
                )
            } else {
                var loadFailed by remember(uri) { mutableStateOf(false) }
                val blurMod = wallpaperBlurModifier(appearance.wallpaperBlurDp)
                Box(modifier = modifier.background(colors.bg)) {
                    AuroraBackdropLayer(
                        colors = colors,
                        animateMotion = appearance.enableMotionEffects,
                        modifier = Modifier.fillMaxSize(),
                    )
                    if (!loadFailed) {
                        AsyncImage(
                            model = uri,
                            contentDescription = null,
                            contentScale = ContentScale.Crop,
                            onState = { state ->
                                if (state is AsyncImagePainter.State.Error) {
                                    loadFailed = true
                                }
                            },
                            modifier = Modifier
                                .fillMaxSize()
                                .then(blurMod),
                        )
                        WallpaperHarmonizedVeil(colors = colors, modifier = Modifier.fillMaxSize())
                    }
                }
            }
        }
    }
}

private fun wallpaperBlurModifier(blurDp: Float): Modifier {
    val clamped = blurDp.coerceIn(0f, 40f)
    return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && clamped > 0.5f) {
        Modifier.blur(clamped.dp)
    } else {
        Modifier
    }
}

@Composable
private fun AuroraBackdropLayer(
    colors: DreaminaColors,
    animateMotion: Boolean,
    modifier: Modifier = Modifier,
) {
    val drift = if (animateMotion) {
        val infiniteTransition = rememberInfiniteTransition(label = "auroraBackdropDrift")
        infiniteTransition.animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 14000, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "auroraDriftPhase",
        )
    } else {
        null
    }

    Canvas(modifier = modifier.background(colors.bg)) {
        val phase = drift?.value ?: 0.5f
        val tint = if (colors.isDark) 0.11f else 0.075f
        drawRect(
            brush = Brush.linearGradient(
                colors = listOf(
                    colors.ambientGlowPrimary.copy(alpha = tint),
                    colors.ambientGlowSecondary.copy(alpha = tint * 0.4f),
                    Color.Transparent,
                ),
                end = Offset(size.width * (0.35f + phase * 0.4f), size.height * 0.58f),
            ),
        )
    }
}

@Composable
private fun WallpaperHarmonizedVeil(
    colors: DreaminaColors,
    modifier: Modifier = Modifier,
) {
    val veilBrush = if (colors.isDark) {
        Brush.verticalGradient(
            0.0f to Color(0xFF0C0C10).copy(alpha = 0.68f),
            0.45f to Color(0xFF101016).copy(alpha = 0.58f),
            1.0f to Color(0xFF0B0B0F).copy(alpha = 0.80f),
        )
    } else {
        Brush.verticalGradient(
            0.0f to Color(0xFFF8F8FC).copy(alpha = 0.78f),
            0.45f to Color(0xFFF5F5FA).copy(alpha = 0.72f),
            1.0f to Color(0xFFF7F7FB).copy(alpha = 0.86f),
        )
    }

    Box(modifier = modifier.background(veilBrush)) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.radialGradient(
                        colors = listOf(
                            colors.ambientGlowPrimary.copy(alpha = if (colors.isDark) 0.14f else 0.08f),
                            Color.Transparent,
                        ),
                    ),
                ),
        )
    }
}

@Composable
fun DreaminaShimmerText(
    text: String,
    style: TextStyle,
    baseColor: Color,
    highlightColor: Color,
    active: Boolean = true,
    modifier: Modifier = Modifier,
    maxLines: Int = 1,
) {
    val motionEnabled = LocalAppearanceSettings.current.enableMotionEffects
    if (!active || !motionEnabled) {
        Text(
            text = text,
            style = style,
            color = baseColor,
            maxLines = maxLines,
            overflow = TextOverflow.Ellipsis,
            modifier = modifier,
        )
        return
    }

    var textSize by remember { mutableStateOf(IntSize.Zero) }
    val infiniteTransition = rememberInfiniteTransition(label = "shimmerTextSweep")
    val progress by infiniteTransition.animateFloat(
        initialValue = -0.35f,
        targetValue = 1.35f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1800, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerTextProgress",
    )

    val width = textSize.width.toFloat().coerceAtLeast(1f)
    val bandWidth = (width * 0.36f).coerceAtLeast(48f)
    val startX = progress * width - bandWidth / 2f
    val brush = Brush.linearGradient(
        colors = listOf(baseColor, highlightColor, baseColor),
        start = Offset(startX, 0f),
        end = Offset(startX + bandWidth, 0f),
    )

    Text(
        text = text,
        style = style.copy(brush = brush),
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
        modifier = modifier.onSizeChanged { textSize = it },
    )
}
