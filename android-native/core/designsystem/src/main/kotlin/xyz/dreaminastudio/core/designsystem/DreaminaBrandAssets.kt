package xyz.dreaminastudio.core.designsystem

import androidx.annotation.DrawableRes
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.imageResource
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import java.util.Locale
import kotlin.math.roundToInt

@Composable
fun DreaminaProviderIcon(
    provider: String,
    modifier: Modifier = Modifier,
    size: Dp = 18.dp,
) {
    val normalized = provider.trim().lowercase(Locale.ROOT)
    val resId = when {
        normalized.contains("jimeng") || normalized.contains("seedance") -> R.drawable.ic_provider_jimeng
        normalized.contains("minimax") || normalized.contains("hailuo") -> R.drawable.ic_provider_minimax
        normalized.contains("volc") || normalized.contains("ark") -> R.drawable.ic_provider_volcengine
        normalized.contains("comfy") -> R.drawable.ic_provider_comfyui
        else -> null
    }

    if (resId != null) {
        Image(
            painter = painterResource(id = resId),
            contentDescription = provider,
            modifier = modifier.size(size),
        )
    } else {
        Icon(
            imageVector = Icons.Rounded.AutoAwesome,
            contentDescription = provider,
            tint = DreaminaTheme.colors.brand,
            modifier = modifier.size(size),
        )
    }
}

data class ShotTemplateItem(
    val id: String,
    val title: String,
    val subtitle: String,
    val prompt: String,
    @param:DrawableRes val imageRes: Int,
)

val DreaminaShotTemplates: List<ShotTemplateItem> = listOf(
    ShotTemplateItem(
        id = "atmosphere",
        title = "氛围大片",
        subtitle = "电影光影 · 情绪叙事",
        prompt = "电影感逆光氛围，柔和体积光穿透薄雾，细腻胶片颗粒，浅景深构图，高级静谧色调",
        imageRes = R.drawable.tpl_atmosphere,
    ),
    ShotTemplateItem(
        id = "portrait",
        title = "质感人像",
        subtitle = "胶片肌理 · 浅景深",
        prompt = "85mm 电影定焦人像，自然窗口侧光勾勒轮廓，真实皮肤纹理与眼神光，柔和虚化背景",
        imageRes = R.drawable.tpl_portrait,
    ),
    ShotTemplateItem(
        id = "product",
        title = "商业产品",
        subtitle = "棚拍高光 · 静物质感",
        prompt = "极简高端商业棚拍，精准高光过渡与材质反射，干净纯色台面投影，微距细节清晰锐利",
        imageRes = R.drawable.tpl_product,
    ),
    ShotTemplateItem(
        id = "turntable",
        title = "环绕展示",
        subtitle = "360° 运镜 · 空间纵深",
        prompt = "稳定流畅的 360 度环绕推进镜头，主体居中保持稳定，环境光影随视角自然流转",
        imageRes = R.drawable.tpl_turntable,
    ),
)

@DrawableRes
val DreaminaAuthWallpaperRes: Int = R.drawable.bg_auth_wallpaper

@DrawableRes
val DreaminaHomeHeroRes: Int = R.drawable.bg_home_hero

private const val PET_TOTAL_FRAMES = 36

@Composable
fun DreaminaWorkspacePet(
    isBusy: Boolean,
    statusHint: String? = null,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val motionEnabled = LocalAppearanceSettings.current.enableMotionEffects
    val haptic = LocalHapticFeedback.current
    val spriteSheet = ImageBitmap.imageResource(id = R.drawable.pet_cat_sheet)

    var tapCount by remember { mutableIntStateOf(0) }
    var speechText by remember { mutableStateOf<String?>(null) }
    var reactionFrame by remember { mutableIntStateOf(-1) }

    LaunchedEffect(tapCount) {
        if (tapCount > 0) {
            val reactionFrames = if (isBusy) listOf(16, 17, 18, 19, 20, 14) else listOf(20, 21, 22, 23, 24, 0)
            for (frame in reactionFrames) {
                reactionFrame = frame
                delay(110L)
            }
            reactionFrame = -1
        }
    }

    LaunchedEffect(speechText, tapCount) {
        if (speechText != null) {
            delay(2400L)
            speechText = null
        }
    }

    val idleFrame = if (isBusy && motionEnabled) {
        val infiniteTransition = rememberInfiniteTransition(label = "workspacePetFrames")
        val step by infiniteTransition.animateFloat(
            initialValue = 26f,
            targetValue = 35.9f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 1600),
                repeatMode = RepeatMode.Restart,
            ),
            label = "workspacePetIdleFrame",
        )
        step.toInt().coerceIn(26, 35)
    } else if (isBusy) {
        14
    } else {
        0
    }

    val breathScale = if (motionEnabled) {
        val infiniteTransition = rememberInfiniteTransition(label = "workspacePetBreath")
        val value by infiniteTransition.animateFloat(
            initialValue = 1f,
            targetValue = if (isBusy) 1.05f else 1.025f,
            animationSpec = infiniteRepeatable(
                animation = tween(
                    durationMillis = if (isBusy) 1100 else 2200,
                    easing = FastOutSlowInEasing,
                ),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "workspacePetBreathScale",
        )
        value
    } else {
        1f
    }

    val activeFrame = if (reactionFrame >= 0) reactionFrame else idleFrame
    val bubbleMessage = speechText ?: statusHint?.takeIf { isBusy && it.isNotBlank() }

    Row(
        modifier = modifier,
        verticalAlignment = Alignment.Bottom,
    ) {
        AnimatedVisibility(
            visible = !bubbleMessage.isNullOrBlank(),
            enter = fadeIn(tween(180)) + scaleIn(initialScale = 0.88f, animationSpec = tween(180)),
            exit = fadeOut(tween(180)) + scaleOut(targetScale = 0.90f, animationSpec = tween(180)),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(
                    shape = CircleShape,
                    color = colors.glassSurfaceStrong,
                    border = BorderStroke(
                        1.dp,
                        Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
                    ),
                    shadowElevation = 4.dp,
                ) {
                    Text(
                        text = bubbleMessage.orEmpty(),
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                        color = colors.ink,
                        maxLines = 1,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                    )
                }
                Spacer(modifier = Modifier.width(6.dp))
            }
        }

        val interactionSource = remember { MutableInteractionSource() }
        Box(
            modifier = Modifier
                .clickable(
                    interactionSource = interactionSource,
                    indication = null,
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        tapCount += 1
                        speechText = when {
                            !statusHint.isNullOrBlank() && tapCount % 3 == 0 -> statusHint
                            tapCount % 2 == 1 -> "喵～"
                            else -> "呼噜～"
                        }
                    },
                )
                .padding(horizontal = 4.dp, vertical = 2.dp),
            contentAlignment = Alignment.BottomCenter,
        ) {
            Canvas(
                modifier = Modifier
                    .size(width = 60.dp, height = 36.dp)
                    .graphicsLayer {
                        scaleX = breathScale
                        scaleY = breathScale
                    },
            ) {
                val frameW = (spriteSheet.width / PET_TOTAL_FRAMES).coerceAtLeast(1)
                val frameH = spriteSheet.height.coerceAtLeast(1)
                val clampedFrame = activeFrame.coerceIn(0, PET_TOTAL_FRAMES - 1)
                drawImage(
                    image = spriteSheet,
                    srcOffset = IntOffset(clampedFrame * frameW, 0),
                    srcSize = IntSize(frameW, frameH),
                    dstOffset = IntOffset.Zero,
                    dstSize = IntSize(size.width.roundToInt(), size.height.roundToInt()),
                    filterQuality = FilterQuality.None,
                )
            }
        }
    }
}
