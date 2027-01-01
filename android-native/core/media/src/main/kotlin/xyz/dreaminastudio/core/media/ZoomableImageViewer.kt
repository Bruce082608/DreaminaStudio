package xyz.dreaminastudio.core.media

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.VectorConverter
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPicture
import xyz.dreaminastudio.core.designsystem.StudioPoster

private const val MIN_ZOOM = 1f
private const val DOUBLE_TAP_ZOOM = 2.5f
private const val MAX_ZOOM = 4f

/**
 * Fullscreen-ready image viewer with Coil 3 shimmer loading, pinch-to-zoom (`1f..4f`),
 * extent-bounded pan when zoomed (leaving 1x horizontal swipes unconsumed for `HorizontalPager`),
 * double-tap zoom toggle (`1f <-> 2.5f`), and single-tap chrome toggle callback.
 */
@Composable
fun ZoomableImageViewer(
    url: String,
    contentDescription: String = "",
    modifier: Modifier = Modifier,
    onTap: (() -> Unit)? = null,
    /** Shown until the picture is there, such as the small version that was tapped. */
    placeholder: (@Composable () -> Unit)? = null,
) {
    val context = LocalContext.current
    val colors = DreaminaTheme.colors
    val scope = rememberCoroutineScope()

    var containerSize by remember { mutableStateOf(IntSize.Zero) }
    var imageIntrinsicSize by remember(url) { mutableStateOf(Size.Unspecified) }
    var settled by remember(url) { mutableStateOf(false) }

    val scaleAnim = remember(url) { Animatable(MIN_ZOOM) }
    val offsetAnim = remember(url) { Animatable(Offset.Zero, Offset.VectorConverter) }

    val clampOffset: (Offset, Float) -> Offset = { candidate, targetScale ->
        if (targetScale <= 1.01f || containerSize.width == 0 || containerSize.height == 0) {
            Offset.Zero
        } else {
            val containerW = containerSize.width.toFloat()
            val containerH = containerSize.height.toFloat()
            val containerAspect = containerW / containerH
            val intrinsic = imageIntrinsicSize
            val imageAspect = if (intrinsic != Size.Unspecified && intrinsic.width > 0f && intrinsic.height > 0f) {
                intrinsic.width / intrinsic.height
            } else {
                containerAspect
            }

            val fittedW: Float
            val fittedH: Float
            if (imageAspect > containerAspect) {
                fittedW = containerW
                fittedH = containerW / imageAspect
            } else {
                fittedH = containerH
                fittedW = containerH * imageAspect
            }

            val maxX = ((fittedW * targetScale - containerW) / 2f).coerceAtLeast(0f)
            val maxY = ((fittedH * targetScale - containerH) / 2f).coerceAtLeast(0f)
            Offset(
                x = candidate.x.coerceIn(-maxX, maxX),
                y = candidate.y.coerceIn(-maxY, maxY),
            )
        }
    }

    val imageRequest = remember(context, url) {
        ImageRequest.Builder(context)
            .data(url)
            .crossfade(true)
            .build()
    }

    Box(
        modifier = modifier
            .clipToBounds()
            .onSizeChanged { containerSize = it }
            .pointerInput(url) {
                detectTapGestures(
                    onTap = { onTap?.invoke() },
                    onDoubleTap = { tapOffset ->
                        scope.launch {
                            val currentScale = scaleAnim.value
                            if (currentScale > 1.05f) {
                                launch {
                                    scaleAnim.animateTo(
                                        targetValue = MIN_ZOOM,
                                        animationSpec = spring(dampingRatio = 0.85f, stiffness = 420f),
                                    )
                                }
                                launch {
                                    offsetAnim.animateTo(
                                        targetValue = Offset.Zero,
                                        animationSpec = spring(dampingRatio = 0.85f, stiffness = 420f),
                                    )
                                }
                            } else {
                                val center = Offset(
                                    x = containerSize.width / 2f,
                                    y = containerSize.height / 2f,
                                )
                                val deltaFromCenter = tapOffset - center
                                val rawTargetOffset = -deltaFromCenter * (DOUBLE_TAP_ZOOM - 1f)
                                val boundedOffset = clampOffset(rawTargetOffset, DOUBLE_TAP_ZOOM)
                                launch {
                                    scaleAnim.animateTo(
                                        targetValue = DOUBLE_TAP_ZOOM,
                                        animationSpec = spring(dampingRatio = 0.82f, stiffness = 380f),
                                    )
                                }
                                launch {
                                    offsetAnim.animateTo(
                                        targetValue = boundedOffset,
                                        animationSpec = spring(dampingRatio = 0.82f, stiffness = 380f),
                                    )
                                }
                            }
                        }
                    },
                )
            }
            .pointerInput(url) {
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    var gestureZooming = false
                    do {
                        val event = awaitPointerEvent()
                        val pointerCount = event.changes.count { it.pressed }
                        val zoomChange = event.calculateZoom()
                        val panChange = event.calculatePan()

                        if (pointerCount >= 2 || kotlin.math.abs(zoomChange - 1f) > 0.01f) {
                            gestureZooming = true
                        }

                        val currentScale = scaleAnim.value
                        val shouldConsume = gestureZooming || currentScale > 1.01f

                        if (shouldConsume && (zoomChange != 1f || panChange != Offset.Zero)) {
                            val newScale = (currentScale * zoomChange).coerceIn(MIN_ZOOM, MAX_ZOOM)
                            val centroid = event.calculateCentroid(useCurrent = false)
                            val center = Offset(
                                x = containerSize.width / 2f,
                                y = containerSize.height / 2f,
                            )
                            val scaleRatio = if (currentScale > 0f) newScale / currentScale else 1f
                            val nextOffsetRaw = if (centroid != Offset.Unspecified) {
                                val focus = centroid - center
                                (offsetAnim.value - focus) * scaleRatio + focus + panChange
                            } else {
                                offsetAnim.value + panChange
                            }
                            val boundedOffset = clampOffset(nextOffsetRaw, newScale)

                            scope.launch {
                                scaleAnim.snapTo(newScale)
                                offsetAnim.snapTo(boundedOffset)
                            }
                            event.changes.forEach { change ->
                                if (change.pressed) {
                                    change.consume()
                                }
                            }
                        }
                    } while (event.changes.any { it.pressed })

                    if (scaleAnim.value <= 1.02f && (scaleAnim.value != MIN_ZOOM || offsetAnim.value != Offset.Zero)) {
                        scope.launch {
                            launch {
                                scaleAnim.animateTo(
                                    targetValue = MIN_ZOOM,
                                    animationSpec = spring(dampingRatio = 0.85f, stiffness = 420f),
                                )
                            }
                            launch {
                                offsetAnim.animateTo(
                                    targetValue = Offset.Zero,
                                    animationSpec = spring(dampingRatio = 0.85f, stiffness = 420f),
                                )
                            }
                        }
                    }
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        val zoomed = Modifier.fillMaxSize().graphicsLayer {
            scaleX = scaleAnim.value
            scaleY = scaleAnim.value
            translationX = offsetAnim.value.x
            translationY = offsetAnim.value.y
        }
        // Under the full picture until that one is drawn, so there is no empty moment between the two.
        if (placeholder != null && !settled) Box(zoomed) { placeholder() }
        SubcomposeAsyncImage(
            model = imageRequest,
            contentDescription = contentDescription,
            contentScale = ContentScale.Fit,
            modifier = zoomed,
            loading = {
                if (placeholder == null) DreaminaShimmerBox(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(24.dp),
                    shape = RoundedCornerShape(16.dp),
                )
            },
            error = {
                settled = true
                Column(
                    modifier = Modifier.fillMaxSize(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Icon(
                        imageVector = StudioIcons.BrokenImage,
                        contentDescription = null,
                        tint = colors.warm,
                        modifier = Modifier.size(36.dp),
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "图片加载失败",
                        style = MaterialTheme.typography.bodySmall,
                        color = Color.White.copy(alpha = 0.72f),
                    )
                }
            },
            success = { state ->
                imageIntrinsicSize = state.painter.intrinsicSize
                settled = true
                Image(
                    painter = state.painter,
                    contentDescription = contentDescription,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize(),
                )
            },
        )
    }
}

/** The small picture from the list at the place where the large one will be. */
@Composable
fun StagePoster(poster: StudioPoster, modifier: Modifier = Modifier) {
    val painter = poster.painter
    if (painter != null) {
        Image(painter, contentDescription = null, modifier = modifier.fillMaxSize(), contentScale = ContentScale.Fit)
    } else {
        StudioPicture(poster.url, contentDescription = null, modifier = modifier.fillMaxSize(), contentScale = ContentScale.Fit, shimmer = false)
    }
}
