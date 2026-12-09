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
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.draw.shadow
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
        val value by infiniteTransition.animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 14000, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "auroraDriftPhase",
        )
        value
    } else {
        0.5f
    }

    val baseColor = if (colors.isDark) Color(0xFF0E0E13) else Color(0xFFF7F7FA)
    val primaryAlpha = if (colors.isDark) 0.24f else 0.17f
    val secondaryAlpha = if (colors.isDark) 0.18f else 0.14f
    val warmWash = if (colors.isDark) Color(0xFF2B2338) else Color(0xFFF3E8DF)
    val warmAlpha = if (colors.isDark) 0.16f else 0.34f

    Canvas(modifier = modifier.background(baseColor)) {
        val w = size.width.coerceAtLeast(1f)
        val h = size.height.coerceAtLeast(1f)
        val maxDim = maxOf(w, h)

        val primaryCenter = Offset(
            x = w * (0.14f + 0.10f * drift),
            y = h * (0.10f + 0.06f * (1f - drift)),
        )
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(
                    colors.ambientGlowPrimary.copy(alpha = primaryAlpha),
                    colors.ambientGlowPrimary.copy(alpha = primaryAlpha * 0.35f),
                    Color.Transparent,
                ),
                center = primaryCenter,
                radius = maxDim * 0.68f,
            ),
            radius = maxDim * 0.68f,
            center = primaryCenter,
        )

        val secondaryCenter = Offset(
            x = w * (0.86f - 0.10f * drift),
            y = h * (0.28f + 0.09f * drift),
        )
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(
                    colors.ambientGlowSecondary.copy(alpha = secondaryAlpha),
                    colors.ambientGlowSecondary.copy(alpha = secondaryAlpha * 0.30f),
                    Color.Transparent,
                ),
                center = secondaryCenter,
                radius = maxDim * 0.62f,
            ),
            radius = maxDim * 0.62f,
            center = secondaryCenter,
        )

        val warmCenter = Offset(
            x = w * (0.50f + 0.08f * (drift - 0.5f)),
            y = h * (0.88f - 0.06f * drift),
        )
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(
                    warmWash.copy(alpha = warmAlpha),
                    Color.Transparent,
                ),
                center = warmCenter,
                radius = maxDim * 0.64f,
            ),
            radius = maxDim * 0.64f,
            center = warmCenter,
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
fun DreaminaGlassCard(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(18.dp),
    contentPadding: PaddingValues = PaddingValues(16.dp),
    onClick: (() -> Unit)? = null,
    containerColor: Color = DreaminaTheme.colors.glassSurface,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val border = BorderStroke(
        width = 1.dp,
        brush = Brush.verticalGradient(
            colors = listOf(colors.glassHighlight, colors.glassBorder),
        ),
    )

    if (onClick != null) {
        val interactionSource = remember { MutableInteractionSource() }
        Surface(
            onClick = onClick,
            modifier = modifier.tactilePress(enabled = true, interactionSource = interactionSource),
            shape = shape,
            color = containerColor,
            border = border,
            interactionSource = interactionSource,
        ) {
            Column(
                modifier = Modifier.padding(contentPadding),
                content = content,
            )
        }
    } else {
        Surface(
            modifier = modifier,
            shape = shape,
            color = containerColor,
            border = border,
        ) {
            Column(
                modifier = Modifier.padding(contentPadding),
                content = content,
            )
        }
    }
}

@Composable
fun DreaminaProgressiveTopBar(
    modifier: Modifier = Modifier,
    contentPadding: PaddingValues = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
    content: @Composable RowScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val fadeBrush = Brush.verticalGradient(
        0.0f to colors.bg.copy(alpha = 0.94f),
        0.55f to colors.bg.copy(alpha = 0.78f),
        0.84f to colors.bg.copy(alpha = 0.32f),
        1.0f to Color.Transparent,
    )

    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(fadeBrush)
            .padding(contentPadding),
        verticalAlignment = Alignment.CenterVertically,
        content = content,
    )
}

@Composable
fun DreaminaProgressiveBottomVeil(
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val veilBrush = Brush.verticalGradient(
        0.0f to Color.Transparent,
        0.35f to colors.bg.copy(alpha = 0.36f),
        0.72f to colors.bg.copy(alpha = 0.80f),
        1.0f to colors.bg.copy(alpha = 0.95f),
    )
    Box(
        modifier = modifier
            .fillMaxWidth()
            .background(veilBrush),
    )
}

@Composable
fun <T> DreaminaFloatingDock(
    items: List<T>,
    selected: T,
    label: (T) -> String,
    icon: (T) -> ImageVector,
    badgeCount: (T) -> Int = { 0 },
    showLiveDot: (T) -> Boolean = { false },
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (items.isEmpty()) return

    val colors = DreaminaTheme.colors
    val haptic = LocalHapticFeedback.current
    val density = LocalDensity.current
    var trackSize by remember { mutableStateOf(IntSize.Zero) }

    val selectedIndex = items.indexOf(selected).coerceAtLeast(0)
    val itemWidthPx = trackSize.width.toFloat() / items.size.coerceAtLeast(1)
    val indicatorOffsetPx by animateFloatAsState(
        targetValue = itemWidthPx * selectedIndex,
        animationSpec = spring(dampingRatio = 0.76f, stiffness = 460f),
        label = "floatingDockIndicatorOffset",
    )

    val dockShape = RoundedCornerShape(28.dp)
    val dockBorder = Brush.verticalGradient(
        colors = listOf(colors.glassHighlight, colors.glassBorder),
    )

    Box(
        modifier = modifier
            .height(54.dp)
            .shadow(
                elevation = if (colors.isDark) 16.dp else 12.dp,
                shape = dockShape,
                ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.45f else 0.14f),
                spotColor = colors.brand.copy(alpha = if (colors.isDark) 0.24f else 0.16f),
                clip = false,
            )
            .clip(dockShape)
            .background(colors.dockBg)
            .border(1.dp, dockBorder, dockShape)
            .padding(4.dp),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .onSizeChanged { trackSize = it },
        ) {
            if (trackSize.width > 0 && trackSize.height > 0) {
                Box(
                    modifier = Modifier
                        .graphicsLayer { translationX = indicatorOffsetPx }
                        .width(with(density) { itemWidthPx.toDp() })
                        .fillMaxHeight()
                        .clip(RoundedCornerShape(24.dp))
                        .background(colors.dockIndicator)
                        .border(
                            width = 0.75.dp,
                            color = colors.brandLine.copy(alpha = 0.75f),
                            shape = RoundedCornerShape(24.dp),
                        ),
                )
            }

            Row(
                modifier = Modifier.fillMaxSize(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                items.forEach { item ->
                    val isSelected = item == selected
                    val count = badgeCount(item)
                    val liveDot = showLiveDot(item)
                    val contentColor by animateColorAsState(
                        targetValue = if (isSelected) colors.brandInk else colors.muted,
                        animationSpec = tween(durationMillis = 180),
                        label = "dockItemColor",
                    )
                    val iconScale by animateFloatAsState(
                        targetValue = if (isSelected) 1.08f else 1f,
                        animationSpec = spring(dampingRatio = 0.56f, stiffness = 480f),
                        label = "dockIconBounce",
                    )
                    val interactionSource = remember { MutableInteractionSource() }

                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .clip(RoundedCornerShape(24.dp))
                            .clickable(
                                interactionSource = interactionSource,
                                indication = null,
                                role = Role.Tab,
                                onClick = {
                                    if (!isSelected) {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    }
                                    onSelect(item)
                                },
                            )
                            .padding(horizontal = 4.dp, vertical = 2.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.Center,
                    ) {
                        Box(contentAlignment = Alignment.TopEnd) {
                            Icon(
                                imageVector = icon(item),
                                contentDescription = label(item),
                                tint = contentColor,
                                modifier = Modifier
                                    .size(19.dp)
                                    .graphicsLayer {
                                        scaleX = iconScale
                                        scaleY = iconScale
                                    },
                            )
                            if (count > 0) {
                                Box(
                                    modifier = Modifier
                                        .offset(x = 8.dp, y = (-3).dp)
                                        .clip(CircleShape)
                                        .background(colors.brand)
                                        .padding(horizontal = 4.dp, vertical = 0.5.dp),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Text(
                                        text = if (count > 99) "99+" else count.toString(),
                                        style = MaterialTheme.typography.labelSmall.copy(
                                            fontSize = 8.5.sp,
                                            lineHeight = 10.sp,
                                            fontWeight = FontWeight.Bold,
                                        ),
                                        color = colors.onBrand,
                                        maxLines = 1,
                                    )
                                }
                            } else if (liveDot) {
                                Box(
                                    modifier = Modifier
                                        .offset(x = 4.dp, y = (-1).dp)
                                        .size(6.dp)
                                        .clip(CircleShape)
                                        .background(colors.brand)
                                        .border(1.dp, colors.dockBg, CircleShape),
                                )
                            }
                        }
                        Spacer(modifier = Modifier.height(1.dp))
                        Text(
                            text = label(item),
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.sp,
                                lineHeight = 12.sp,
                                fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = contentColor,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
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
