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
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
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
import androidx.compose.ui.draw.shadow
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
 * Editorial segmented tab control with a spring-animated sliding pill indicator
 * and subtle haptic feedback on tab switches.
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
    var trackSize by remember { mutableStateOf(IntSize.Zero) }

    val selectedIndex = options.indexOf(selected).coerceAtLeast(0)
    val segmentWidthPx = trackSize.width.toFloat() / options.size.coerceAtLeast(1)
    val indicatorOffsetPx by animateFloatAsState(
        targetValue = segmentWidthPx * selectedIndex,
        animationSpec = if (DreaminaTheme.appearance.enableMotionEffects) spring(0.78f, 480f) else tween(0),
        label = "segmentedIndicatorOffset",
    )

    Box(
        modifier = modifier
            .clip(RoundedCornerShape(15.dp))
            .background(colors.surfaceSubtle.copy(alpha = 0.95f))
            .padding(3.dp),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .onSizeChanged { trackSize = it },
        ) {
            if (trackSize.width > 0 && trackSize.height > 0) {
                Box(
                    modifier = Modifier
                        .graphicsLayer { translationX = indicatorOffsetPx }
                        .width(with(density) { segmentWidthPx.toDp() })
                        .height(with(density) { trackSize.height.toDp() })
                        .shadow(2.dp, RoundedCornerShape(12.dp))
                        .background(
                            if (colors.isDark) colors.brandSoft else colors.surfaceElevated.copy(alpha = 1f),
                            RoundedCornerShape(12.dp),
                        ),
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                options.forEach { option ->
                    val isSelected = option == selected
                    val contentColor by animateColorAsState(
                        targetValue = if (isSelected) colors.brandInk else colors.muted,
                        animationSpec = tween(if (DreaminaTheme.appearance.enableMotionEffects) 180 else 0),
                        label = "segmentContentColor",
                    )
                    val interactionSource = remember { MutableInteractionSource() }

                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(12.dp))
                            .selectable(
                                selected = isSelected,
                                interactionSource = interactionSource,
                                indication = null,
                                role = Role.Tab,
                                onClick = {
                                    if (!isSelected) {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    }
                                    onSelect(option)
                                },
                            )
                            .padding(horizontal = 5.dp, vertical = 11.dp),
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
                                style = MaterialTheme.typography.labelLarge.copy(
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
}

/**
 * Crisp editorial pill chip with smooth animated background, border, and content colors.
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
    val interactionSource = remember { MutableInteractionSource() }

    val containerColor by animateColorAsState(
        targetValue = when {
            !enabled -> colors.surfaceSubtle.copy(alpha = 0.65f)
            selected -> colors.ink
            else -> colors.surface
        },
        animationSpec = tween(if (DreaminaTheme.appearance.enableMotionEffects) 180 else 0),
        label = "pillContainerColor",
    )
    val borderColor by animateColorAsState(
        targetValue = when {
            !enabled -> colors.lineSoft
            selected -> colors.ink
            else -> colors.line
        },
        animationSpec = tween(if (DreaminaTheme.appearance.enableMotionEffects) 180 else 0),
        label = "pillBorderColor",
    )
    val contentColor by animateColorAsState(
        targetValue = when {
            !enabled -> colors.faint
            selected -> colors.onInk
            else -> colors.muted
        },
        animationSpec = tween(if (DreaminaTheme.appearance.enableMotionEffects) 180 else 0),
        label = "pillContentColor",
    )

    Surface(
        selected = selected,
        onClick = onClick,
        modifier = modifier.tactilePress(enabled = enabled, interactionSource = interactionSource),
        enabled = enabled,
        shape = CircleShape,
        color = containerColor,
        border = BorderStroke(1.dp, borderColor),
        interactionSource = interactionSource,
    ) {
        CompositionLocalProvider(LocalContentColor provides contentColor) {
            Row(
                modifier = Modifier.padding(horizontal = 13.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (leadingContent != null) {
                    leadingContent()
                }
                Text(
                    text = label,
                    style = MaterialTheme.typography.bodySmall.copy(
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                    ),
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
            color = color.copy(alpha = 0.10f),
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
 * Sleek animated progress bar with `brand` -> `brandInk` gradient fill and a subtle
 * flowing highlight sweep while [active].
 */
@Composable
fun DreaminaLiveProgressBar(
    progress: Float,
    modifier: Modifier = Modifier,
    active: Boolean = progress in 0.001f..0.999f,
    trackColor: Color = DreaminaTheme.colors.surfaceSubtle,
    height: Dp = 6.dp,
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
            .clip(CircleShape)
            .border(0.5.dp, colors.line, CircleShape),
    ) {
        val radius = CornerRadius(size.height / 2f, size.height / 2f)
        drawRoundRect(
            color = trackColor,
            cornerRadius = radius,
        )

        val fillWidth = size.width * animatedProgress
        if (fillWidth > 0.5f) {
            val fillBrush = Brush.horizontalGradient(
                colors = listOf(colors.brand, colors.brandInk),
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
                                Color.White.copy(alpha = 0.36f),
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
 * Frosted dark circular icon button for cinema fullscreen players and media overlays.
 */
@Composable
fun DreaminaGlassIconButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    size: Dp = 42.dp,
    contentColor: Color = Color.White,
    content: @Composable () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val interactionSource = remember { MutableInteractionSource() }
    val resolvedContentColor = if (enabled) contentColor else contentColor.copy(alpha = 0.45f)

    Surface(
        onClick = onClick,
        modifier = modifier
            .size(size)
            .tactilePress(enabled = enabled, interactionSource = interactionSource),
        enabled = enabled,
        shape = CircleShape,
        color = colors.surfaceGlass,
        contentColor = resolvedContentColor,
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
        interactionSource = interactionSource,
    ) {
        Box(contentAlignment = Alignment.Center) {
            CompositionLocalProvider(LocalContentColor provides resolvedContentColor) {
                content()
            }
        }
    }
}

/**
 * Clean editorial empty state with circular icon badge, title, subtitle, and optional CTA.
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
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 28.dp, vertical = 36.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Surface(
            modifier = Modifier.size(56.dp),
            shape = CircleShape,
            color = colors.surfaceSubtle,
            border = BorderStroke(1.dp, colors.line),
        ) {
            Box(contentAlignment = Alignment.Center) {
                CompositionLocalProvider(LocalContentColor provides colors.muted) {
                    icon()
                }
            }
        }
        Spacer(modifier = Modifier.height(16.dp))
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = colors.ink,
            textAlign = TextAlign.Center,
        )
        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = subtitle,
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
            textAlign = TextAlign.Center,
        )
        if (!actionLabel.isNullOrBlank() && onAction != null) {
            Spacer(modifier = Modifier.height(20.dp))
            DreaminaSecondaryButton(
                text = actionLabel,
                onClick = onAction,
                borderColor = colors.lineHover,
            )
        }
    }
}

/**
 * Elevated floating editorial pill banner for instant feedback and quick navigation actions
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
    val containerColor = if (colors.isDark) colors.surfaceElevated else colors.ink
    val contentColor = if (colors.isDark) colors.ink else colors.onInk
    val borderColor = if (colors.isDark) colors.lineHover else Color.White.copy(alpha = 0.12f)
    val accentColor = if (colors.isDark) colors.brand else Color(0xFFB5B9FF)

    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(22.dp),
        color = containerColor,
        contentColor = contentColor,
        shadowElevation = 10.dp,
        border = BorderStroke(1.dp, borderColor),
    ) {
        Row(
            modifier = Modifier.padding(
                start = 16.dp,
                end = if (onDismiss != null) 8.dp else 12.dp,
                top = 10.dp,
                bottom = 10.dp,
            ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (leadingIcon != null) {
                CompositionLocalProvider(LocalContentColor provides accentColor) {
                    leadingIcon()
                }
            }
            Text(
                text = message,
                modifier = Modifier.weight(1f, fill = false),
                style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                color = contentColor,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            if (!actionLabel.isNullOrBlank() && onAction != null) {
                val actionInteraction = remember { MutableInteractionSource() }
                Box(
                    modifier = Modifier
                        .tactilePress(interactionSource = actionInteraction)
                        .clip(CircleShape)
                        .clickable(
                            interactionSource = actionInteraction,
                            indication = null,
                            onClick = onAction,
                        )
                        .padding(horizontal = 8.dp, vertical = 4.dp),
                ) {
                    Text(
                        text = actionLabel,
                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = accentColor,
                        maxLines = 1,
                    )
                }
            }
            if (onDismiss != null) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(CircleShape)
                        .clickable(onClick = onDismiss),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "关闭",
                        modifier = Modifier.size(16.dp),
                        tint = contentColor.copy(alpha = 0.65f),
                    )
                }
            }
        }
    }
}
