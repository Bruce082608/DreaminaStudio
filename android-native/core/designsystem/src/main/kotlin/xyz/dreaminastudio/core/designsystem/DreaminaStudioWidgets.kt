package xyz.dreaminastudio.core.designsystem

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
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp

/**
 * Two to four choices on one light track; the chosen one sits on a white capsule.
 */
@Composable
fun <T> DreaminaSegmentedControl(
    options: List<T>,
    selected: T,
    label: (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
    icon: (@Composable (T) -> Unit)? = null,
) {
    if (options.isEmpty()) return

    val colors = DreaminaTheme.colors
    val haptic = LocalHapticFeedback.current
    val density = LocalDensity.current
    val motion = DreaminaTheme.appearance.enableMotionEffects
    var trackSize by remember { mutableStateOf(IntSize.Zero) }
    val onSheet = LocalStudioFill.current != Color.Unspecified
    val track = if (onSheet) colors.drawerCard else colors.surfaceSubtle
    val pill = when {
        onSheet -> colors.card
        colors.isDark -> colors.lineHover
        else -> colors.surfaceOpaque
    }

    val selectedIndex = options.indexOf(selected).coerceAtLeast(0)
    val segmentWidthPx = trackSize.width.toFloat() / options.size.coerceAtLeast(1)
    val indicatorOffsetPx by animateFloatAsState(
        targetValue = segmentWidthPx * selectedIndex,
        animationSpec = if (motion) spring(0.86f, 520f) else tween(0),
        label = "segmentedIndicatorOffset",
    )

    Box(modifier = modifier.background(track, CircleShape).padding(3.dp)) {
        Box(modifier = Modifier.fillMaxWidth().onSizeChanged { trackSize = it }) {
            if (trackSize.width > 0) {
                Box(
                    modifier = Modifier
                        .graphicsLayer { translationX = indicatorOffsetPx }
                        .width(with(density) { segmentWidthPx.toDp() })
                        .height(with(density) { trackSize.height.toDp() })
                        .background(pill, CircleShape),
                )
            }
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                options.forEach { option ->
                    val isSelected = option == selected
                    val contentColor by animateColorAsState(
                        targetValue = if (isSelected) colors.ink else colors.muted,
                        animationSpec = tween(if (motion) 160 else 0),
                        label = "segmentContentColor",
                    )
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .height(38.dp)
                            .clip(CircleShape)
                            .selectable(
                                selected = isSelected,
                                interactionSource = remember { MutableInteractionSource() },
                                indication = null,
                                role = Role.Tab,
                                onClick = {
                                    if (!isSelected) haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    onSelect(option)
                                },
                            )
                            .padding(horizontal = 8.dp),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        CompositionLocalProvider(LocalContentColor provides contentColor) {
                            if (icon != null) {
                                icon(option)
                                Spacer(modifier = Modifier.width(6.dp))
                            }
                            Text(
                                text = label(option),
                                style = MaterialTheme.typography.titleSmall.copy(
                                    fontWeight = if (isSelected) FontWeight.Medium else FontWeight.Normal,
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
}

/**
 * A capsule choice: black when chosen, quiet otherwise.
 */
@Composable
fun DreaminaSelectablePill(
    selected: Boolean,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    leadingContent: (@Composable () -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val fill = studioFill()
    val duration = if (DreaminaTheme.appearance.enableMotionEffects) 160 else 0
    val containerColor by animateColorAsState(
        targetValue = if (selected && enabled) colors.ink else fill,
        animationSpec = tween(duration),
        label = "pillContainerColor",
    )
    val contentColor by animateColorAsState(
        targetValue = when {
            !enabled -> colors.faint.copy(alpha = 0.6f)
            selected -> colors.onInk
            else -> colors.ink
        },
        animationSpec = tween(duration),
        label = "pillContentColor",
    )
    Surface(
        selected = selected,
        onClick = onClick,
        modifier = modifier,
        enabled = enabled,
        shape = CircleShape,
        color = containerColor,
    ) {
        CompositionLocalProvider(LocalContentColor provides contentColor) {
            Row(
                modifier = Modifier.heightIn(min = 36.dp).padding(horizontal = 14.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
            ) {
                leadingContent?.invoke()
                Text(
                    text = label,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal),
                    color = contentColor,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/**
 * Custom Canvas glyph drawing a miniature rounded frame matching the exact aspect [ratio]
 * string (for example `"16:9"`, `"9:16"`, `"1:1"`, `"21:9"`, `"4:3"`, `"3:4"`, `"3:2"`, `"2:3"`).
 */
@Composable
fun DreaminaRatioIcon(
    ratio: String,
    modifier: Modifier = Modifier,
    color: Color = LocalContentColor.current,
    size: Dp = 16.dp,
    strokeWidth: Dp = 1.4.dp,
    cornerRadius: Dp = 2.5.dp,
) {
    val aspect = remember(ratio) { parseAspectRatio(ratio) }

    Canvas(modifier = modifier.size(size)) {
        val strokePx = strokeWidth.toPx()
        val radiusPx = cornerRadius.toPx()
        val availableW = (this.size.width - strokePx).coerceAtLeast(1f)
        val availableH = (this.size.height - strokePx).coerceAtLeast(1f)

        val (rectW, rectH) = if (aspect >= 1f) {
            val w = availableW
            val h = (availableW / aspect).coerceIn(strokePx * 2.5f, availableH)
            w to h
        } else {
            val h = availableH
            val w = (availableH * aspect).coerceIn(strokePx * 2.5f, availableW)
            w to h
        }

        val left = (this.size.width - rectW) / 2f
        val top = (this.size.height - rectH) / 2f
        val corner = CornerRadius(radiusPx, radiusPx)
        val rectSize = Size(rectW, rectH)
        val topLeft = Offset(left, top)

        drawRoundRect(
            color = color.copy(alpha = 0f),
            topLeft = topLeft,
            size = rectSize,
            cornerRadius = corner,
        )
        drawRoundRect(
            color = color,
            topLeft = topLeft,
            size = rectSize,
            cornerRadius = corner,
            style = Stroke(width = strokePx),
        )
    }
}

private fun parseAspectRatio(ratio: String): Float {
    val parts = ratio.trim().split(":")
    if (parts.size != 2) return 1f
    val w = parts[0].trim().toFloatOrNull() ?: return 1f
    val h = parts[1].trim().toFloatOrNull() ?: return 1f
    if (w <= 0f || h <= 0f) return 1f
    return w / h
}

/**
 * Thin progress bar; a light band moves along the filled part while [active].
 */
@Composable
fun DreaminaLiveProgressBar(
    progress: Float,
    modifier: Modifier = Modifier,
    active: Boolean = progress in 0.001f..0.999f,
    trackColor: Color = DreaminaTheme.colors.surfaceSubtle,
    height: Dp = 4.dp,
) {
    val colors = DreaminaTheme.colors
    val clamped = progress.coerceIn(0f, 1f)
    val motion = DreaminaTheme.appearance.enableMotionEffects
    val animatedProgress by animateFloatAsState(
        targetValue = clamped,
        animationSpec = tween(durationMillis = if (motion) 360 else 0, easing = FastOutSlowInEasing),
        label = "liveProgressValue",
    )

    val sweepFraction = if (active && motion) {
        val infiniteTransition = rememberInfiniteTransition(label = "liveProgressSweep")
        infiniteTransition.animateFloat(
            initialValue = -0.35f,
            targetValue = 1.35f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 1400, easing = LinearEasing),
                repeatMode = RepeatMode.Restart,
            ),
            label = "liveProgressSweepFraction",
        )
    } else {
        null
    }

    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(height)
            .clip(CircleShape),
    ) {
        val radius = CornerRadius(size.height / 2f, size.height / 2f)
        drawRoundRect(
            color = trackColor,
            cornerRadius = radius,
        )

        val fillWidth = size.width * animatedProgress
        if (fillWidth > 0.5f) {
            val fillBrush = Brush.horizontalGradient(
                colors = listOf(colors.brand, colors.brand),
                startX = 0f,
                endX = fillWidth.coerceAtLeast(1f),
            )
            drawRoundRect(
                brush = fillBrush,
                size = Size(fillWidth, size.height),
                cornerRadius = radius,
            )

            if (sweepFraction != null && animatedProgress > 0.02f) {
                val bandWidth = (size.width * 0.24f).coerceAtLeast(size.height * 3f)
                val sweepCenter = fillWidth * sweepFraction.value
                val sweepStart = sweepCenter - bandWidth / 2f
                val sweepEnd = sweepCenter + bandWidth / 2f
                clipRect(right = fillWidth) {
                    drawRoundRect(
                        brush = Brush.horizontalGradient(
                            colors = listOf(
                                Color.Transparent,
                                Color.White.copy(alpha = 0.28f),
                                Color.Transparent,
                            ),
                            startX = sweepStart,
                            endX = sweepEnd,
                        ),
                        size = Size(fillWidth, size.height),
                        cornerRadius = radius,
                    )
                }
            }
        }
    }
}

/**
 * Smooth infinite shimmer placeholder tuned to warm light and dark studio palettes.
 */
@Composable
fun DreaminaShimmerBox(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(12.dp),
) {
    val colors = DreaminaTheme.colors
    var boxSize by remember { mutableStateOf(IntSize.Zero) }
    val infiniteTransition = rememberInfiniteTransition(label = "shimmerBox")
    val progress by infiniteTransition.animateFloat(
        initialValue = -0.5f,
        targetValue = 1.5f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1250, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerTranslate",
    )

    val width = boxSize.width.toFloat().coerceAtLeast(1f)
    val height = boxSize.height.toFloat().coerceAtLeast(1f)
    val sweepSpan = width * 0.65f
    val startX = progress * width - sweepSpan
    val brush = Brush.linearGradient(
        colors = listOf(
            colors.shimmerBase,
            colors.shimmerHighlight,
            colors.shimmerBase,
        ),
        start = Offset(startX, 0f),
        end = Offset(startX + sweepSpan, height * 0.55f),
    )

    Box(
        modifier = modifier
            .onSizeChanged { boxSize = it }
            .clip(shape)
            .background(brush),
    )
}

/**
 * Dark round button for controls that sit on a picture or video.
 */
@Composable
fun DreaminaGlassIconButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    size: Dp = 44.dp,
    contentColor: Color = Color.White,
    content: @Composable () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val resolvedContentColor = if (enabled) contentColor else contentColor.copy(alpha = 0.45f)
    Surface(
        onClick = onClick,
        modifier = modifier.size(size),
        enabled = enabled,
        shape = CircleShape,
        color = colors.surfaceGlass,
        contentColor = resolvedContentColor,
    ) {
        Box(contentAlignment = Alignment.Center) { content() }
    }
}

/**
 * A quiet empty state: thin icon, one line, a note and an optional action.
 */
@Composable
fun DreaminaEmptyState(
    icon: @Composable () -> Unit,
    title: String,
    subtitle: String,
    modifier: Modifier = Modifier,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Column(
        modifier = modifier.fillMaxWidth().padding(horizontal = 32.dp, vertical = 56.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        CompositionLocalProvider(LocalContentColor provides colors.muted) { icon() }
        Spacer(modifier = Modifier.height(14.dp))
        Text(text = title, style = MaterialTheme.typography.titleMedium, color = colors.ink, textAlign = TextAlign.Center)
        Spacer(modifier = Modifier.height(4.dp))
        Text(text = subtitle, style = MaterialTheme.typography.bodyMedium, color = colors.muted, textAlign = TextAlign.Center)
        if (!actionLabel.isNullOrBlank() && onAction != null) {
            Spacer(modifier = Modifier.height(18.dp))
            DreaminaSecondaryButton(text = actionLabel, onClick = onAction)
        }
    }
}

/**
 * Short black capsule message with an optional action
 * (for example `"已提交生成 · 查看进度 →"`).
 */
@Composable
fun DreaminaFloatingBanner(
    message: String,
    modifier: Modifier = Modifier,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
    onDismiss: (() -> Unit)? = null,
    leadingIcon: (@Composable () -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(24.dp),
        color = colors.ink,
        contentColor = colors.onInk,
        shadowElevation = 4.dp,
    ) {
        Row(
            modifier = Modifier.heightIn(min = 44.dp).padding(start = 16.dp, end = if (onDismiss != null) 8.dp else 14.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            leadingIcon?.invoke()
            Text(
                text = message,
                modifier = Modifier.weight(1f, fill = false),
                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal),
                color = colors.onInk,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            if (!actionLabel.isNullOrBlank() && onAction != null) {
                Box(
                    modifier = Modifier
                        .clip(CircleShape)
                        .clickable(onClick = onAction)
                        .padding(horizontal = 8.dp, vertical = 4.dp),
                ) {
                    Text(text = actionLabel, style = MaterialTheme.typography.titleSmall, color = colors.onInk, maxLines = 1)
                }
            }
            if (onDismiss != null) {
                Box(
                    modifier = Modifier.size(28.dp).clip(CircleShape).clickable(onClick = onDismiss),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = StudioIcons.Close, contentDescription = "关闭",
                        modifier = Modifier.size(16.dp), tint = colors.onInk.copy(alpha = 0.65f),
                    )
                }
            }
        }
    }
}
