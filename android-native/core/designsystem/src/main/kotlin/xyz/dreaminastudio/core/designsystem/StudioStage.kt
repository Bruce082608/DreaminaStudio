package xyz.dreaminastudio.core.designsystem

import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.VectorConverter
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.isSpecified
import androidx.compose.ui.graphics.GraphicsLayerScope
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.input.pointer.util.VelocityTracker
import androidx.compose.ui.input.pointer.util.addPointerInputChange
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** A picture in a list that can grow to fill the screen. It is out of sight while its larger self is. */
@Stable
class StudioHeroSpot internal constructor() {
    internal var place: LayoutCoordinates? = null
    internal var away by mutableStateOf(false)
    internal var poster: StudioPoster? = null

    internal fun bounds(): Rect? = place?.takeIf { it.isAttached }?.boundsInWindow()?.takeIf { it.width > 1f && it.height > 1f }
}

/** The tapped picture as it was on the page, to show until the full one is there. */
class StudioPoster internal constructor(
    val url: String,
    /** The picture itself, if it had loaded, so that the full view can show it from its first frame. */
    val painter: Painter?,
)

/** Remembers which picture was tapped last, for the view that opens next. */
class StudioHeroes {
    private var spot: StudioHeroSpot? = null

    /** The pictures on screen right now, by what they were loaded from. */
    internal val onScreen = HashMap<Any, Painter>()

    /** Call when [from] is tapped, just before opening the full view. [image] is what it shows. */
    fun leave(from: StudioHeroSpot, image: String?) {
        from.poster = image?.let { StudioPoster(it, onScreen[it]) }
        spot = from
    }

    internal fun take(): StudioHeroSpot? = spot.also { spot = null }
}

val LocalStudioHeroes = staticCompositionLocalOf { StudioHeroes() }

@Composable
fun rememberHeroSpot(key: Any?): StudioHeroSpot = remember(key) { StudioHeroSpot() }

fun Modifier.studioHeroSpot(spot: StudioHeroSpot): Modifier =
    onPlaced { spot.place = it }.graphicsLayer { alpha = if (spot.away) 0f else 1f }

/** What the content of a [StudioStage] can ask of it. */
@Stable
class StudioStageScope internal constructor(
    /** Plays the way out, then closes. */
    val close: () -> Unit,
    val poster: StudioPoster?,
) {
    /** False while the picture is still on its way in: hold back anything heavy, such as a player. */
    var arrived by mutableStateOf(false)
        internal set
}

/**
 * A black stage over the whole screen for one picture or video. The tapped picture grows into its
 * place and goes back to where it came from. It can be dragged away up or down, and it follows
 * the back gesture. [mediaTop] and [mediaBottom] are the room the media leaves free at the edges.
 */
@Composable
fun StudioStage(
    onClosed: () -> Unit,
    mediaTop: Dp = 0.dp,
    mediaBottom: Dp = 0.dp,
    /** False once something else than the tapped picture is on show, so there is no way back into it. */
    sameMedia: () -> Boolean = { true },
    chrome: @Composable BoxScope.(StudioStageScope) -> Unit,
    content: @Composable BoxScope.(StudioStageScope) -> Unit,
) {
    val heroes = LocalStudioHeroes.current
    val motion = DreaminaTheme.motion
    val backdrop = DreaminaTheme.colors.cinemaBg
    val spot = remember { heroes.take() }
    val at = remember { Animatable(if (motion.on) 0f else 1f) }
    val drag = remember { Animatable(Offset.Zero, Offset.VectorConverter) }
    val pull = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val currentClosed by rememberUpdatedState(onClosed)
    val currentSame by rememberUpdatedState(sameMedia)
    var from by remember { mutableStateOf(spot?.bounds()) }
    var leaving by remember { mutableStateOf(false) }
    val stage = remember {
        StudioStageScope(
            close = {
                if (!leaving) {
                    leaving = true
                    from = if (currentSame()) spot?.bounds() else null
                    if (from == null) spot?.away = false
                    scope.launch { drag.animateTo(Offset.Zero, motion.page(Offset(0.5f, 0.5f))) }
                    scope.launch { pull.animateTo(0f, motion.page(0.001f)) }
                    scope.launch {
                        at.animateTo(0f, motion.page(0.004f))
                        currentClosed()
                    }
                }
            },
            poster = spot?.poster,
        )
    }
    DisposableEffect(spot) {
        onDispose { spot?.away = false }
    }

    Dialog(
        onDismissRequest = stage.close,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
    ) {
        val onBlack by remember { derivedStateOf { at.value > 0.45f } }
        val gone by remember { derivedStateOf { leaving && at.value < 0.12f } }
        StudioStageMotion()
        StudioStageWindow(onBlack, gone)
        LaunchedEffect(Unit) {
            // A new window takes a moment to show. Until it does, the picture on the page stays
            // and nothing moves, so there is neither a gap nor a start that nobody sees.
            if (motion.on) repeat(2) { withFrameNanos {} }
            if (!leaving) {
                spot?.away = true
                at.animateTo(1f, motion.page(0.0005f))
                stage.arrived = true
            }
        }
        PredictiveBackHandler { events ->
            try {
                events.collect { if (motion.on) pull.snapTo(it.progress) }
                stage.close()
            } catch (stopped: CancellationException) {
                scope.launch { pull.animateTo(0f, motion.page(0.001f)) }
                throw stopped
            }
        }
        // How far the picture has been pulled off its place, 0 to 1.
        fun GraphicsLayerScope.away(): Float = max(min(1f, abs(drag.value.y) / (size.height * 0.45f)), pull.value * 0.5f)
        Box(
            Modifier
                .fillMaxSize()
                .drawBehind {
                    val pulled = max(min(1f, abs(drag.value.y) / (size.height * 0.45f)), pull.value * 0.5f)
                    drawRect(backdrop, alpha = (at.value * (1f - 0.75f * pulled)).coerceIn(0f, 1f))
                }
                .pointerInput(Unit) {
                    val speed = VelocityTracker()
                    detectVerticalDragGestures(
                        onDragStart = { speed.resetTracking() },
                        onDragEnd = {
                            val fast = abs(speed.calculateVelocity().y) > 900.dp.toPx()
                            if (fast || abs(drag.value.y) > 110.dp.toPx()) {
                                stage.close()
                            } else {
                                scope.launch { drag.animateTo(Offset.Zero, motion.slide(Offset(0.5f, 0.5f))) }
                            }
                        },
                        onDragCancel = { scope.launch { drag.animateTo(Offset.Zero, motion.slide(Offset(0.5f, 0.5f))) } },
                    ) { change, _ ->
                        speed.addPointerInputChange(change)
                        val step = change.positionChange()
                        change.consume()
                        if (!leaving) scope.launch { drag.snapTo(drag.value + step) }
                    }
                },
        ) {
            Box(
                Modifier.fillMaxSize().graphicsLayer {
                    val t = at.value
                    val smaller = 1f - 0.28f * away()
                    val rect = from
                    val area = Rect(0f, mediaTop.toPx(), size.width, size.height - mediaBottom.toPx())
                    if (rect == null) {
                        val s = lerp(0.9f, 1f, t) * smaller
                        scaleX = s
                        scaleY = s
                        alpha = (t * 1.4f).coerceIn(0f, 1f)
                        translationX = drag.value.x
                        translationY = drag.value.y
                    } else {
                        // The whole picture, where its size is known, and otherwise the cut of it on the page.
                        val whole = stage.poster?.painter?.intrinsicSize?.takeIf { it.isSpecified && it.minDimension > 0f }
                        val full = fit(whole?.let { it.width / it.height } ?: (rect.width / rect.height), area)
                        val small = max(rect.width / full.width, rect.height / full.height)
                        val s = lerp(small, 1f, t) * smaller
                        scaleX = s
                        scaleY = s
                        transformOrigin = TransformOrigin(full.center.x / size.width, full.center.y / size.height)
                        translationX = (rect.center.x - full.center.x) * (1f - t) + drag.value.x
                        translationY = (rect.center.y - full.center.y) * (1f - t) + drag.value.y
                        if (t < 1f) {
                            // Cropped as in the list at the start, whole at the end.
                            val w = lerp(rect.width / small, full.width, t) / 2f
                            val h = lerp(rect.height / small, full.height, t) / 2f
                            shape = StageClip(
                                Rect(full.center.x - w, full.center.y - h, full.center.x + w, full.center.y + h),
                                StudioMetrics.CardCorner.toPx() / small * (1f - t),
                            )
                            clip = true
                        }
                    }
                },
            ) { content(stage) }
            Box(
                Modifier.fillMaxSize().graphicsLayer {
                    alpha = (((at.value - 0.55f) / 0.45f) * (1f - 2.5f * away())).coerceIn(0.01f, 1f)
                },
            ) { chrome(stage) }
        }
    }
}

/** The largest rectangle of this aspect ratio inside [area]. */
private fun fit(aspect: Float, area: Rect): Rect {
    val wide = aspect > area.width / area.height
    val w = if (wide) area.width else area.height * aspect
    val h = if (wide) area.width / aspect else area.height
    return Rect(area.center.x - w / 2f, area.center.y - h / 2f, area.center.x + w / 2f, area.center.y + h / 2f)
}

private data class StageClip(val rect: Rect, val corner: Float) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline =
        Outline.Rounded(RoundRect(rect, CornerRadius(corner)))
}
