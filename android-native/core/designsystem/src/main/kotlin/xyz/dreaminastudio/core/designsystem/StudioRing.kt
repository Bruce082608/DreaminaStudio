package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.withInfiniteAnimationFrameMillis
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.MotionDurationScale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Matrix
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.util.lerp
import kotlin.math.exp
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** One blade of the aperture around 0,0 in a square of 24. The same drawing as AI 导演's in the web app. */
private const val Blade = "M0.35 -11.3A11.3 11.3 0 0 1 9.54 -6.05H-2.68Z"
private const val Tilt = 14f
private val RingOnLight = Color(0xFFBF603F)
private val RingOnDark = Color(0xFFE0926E)

/** The ring on the opening screen. `splash_ring.xml` draws the same size, so the two are one. */
private val OpeningSize = 72.dp

/** Once around in twenty seconds: noticed when looked at, quiet otherwise. */
private const val DegreesPerSecond = 18f
private const val SecondsToSpeed = 0.5f

/** A turn this slow looks the same at half the frames, and costs half. */
private const val RestBetweenFrames = 20L

private val RingPath by lazy {
    Path().apply {
        repeat(6) { k ->
            addPath(
                PathParser().parsePathString(Blade).toPath().apply {
                    transform(Matrix().apply { rotateZ(Tilt + 60f * k) })
                },
            )
        }
    }
}

/** How far the ring has turned. All rings share it, so one that takes over from another carries on at its angle. */
@Stable
class StudioRingState internal constructor() {
    internal var angle by mutableFloatStateOf(0f)
        private set
    private var speed = 0f
    private var last = 0L

    /** The ring on the page that opens, where the one from the opening screen will land. */
    internal var landing: LayoutCoordinates? = null

    /** True while the opening screen has the ring. */
    internal var opening by mutableStateOf(false)

    /** Turns on to [now] in milliseconds, getting up to speed and back to rest gently. False once it rests. */
    internal fun turn(now: Long, on: Boolean, slowness: Float): Boolean {
        val passed = ((now - last) / slowness / 1000f).coerceIn(0f, 0.1f)
        last = now
        val before = speed
        speed += ((if (on) DegreesPerSecond else 0f) - speed) * (1f - exp(-passed / SecondsToSpeed))
        angle = (angle + (before + speed) / 2f * passed) % 360f
        if (!on && speed < 0.3f) speed = 0f
        return on || speed > 0f
    }
}

internal val LocalStudioRing = staticCompositionLocalOf { StudioRingState() }

/** Whether any of the page around is on screen. False under a page that covers it. */
internal val LocalStudioInView = staticCompositionLocalOf<State<Boolean>> { mutableStateOf(true) }

/** AI 导演's ring, turning slowly for as long as it can be seen. */
@Composable
fun StudioRing(modifier: Modifier = Modifier, size: Dp = 44.dp, turning: Boolean = true) {
    val ring = LocalStudioRing.current
    val motion = DreaminaTheme.motion
    val color = if (DreaminaTheme.colors.isDark) RingOnDark else RingOnLight
    val inView by LocalStudioInView.current
    val turn = turning && inView
    LaunchedEffect(ring, turn, motion.on) {
        if (!motion.on) return@LaunchedEffect
        val slowness = (currentCoroutineContext()[MotionDurationScale]?.scaleFactor ?: 1f).coerceAtLeast(0.05f)
        while (withInfiniteAnimationFrameMillis { ring.turn(it, turn, slowness) }) delay(RestBetweenFrames)
    }
    Canvas(modifier.size(size).graphicsLayer { rotationZ = ring.angle }) {
        val unit = this.size.minDimension / 24f
        translate(center.x, center.y) { scale(unit, unit, Offset.Zero) { drawPath(RingPath, color) } }
    }
}

/** The ring in the middle of an empty page, where the one from the opening screen comes to rest. */
@Composable
fun StudioHomeRing(modifier: Modifier = Modifier, size: Dp = 44.dp, turning: Boolean = true) {
    val ring = LocalStudioRing.current
    DisposableEffect(ring) { onDispose { ring.landing = null } }
    Box(modifier.onPlaced { ring.landing = it }.graphicsLayer { alpha = if (ring.opening) 0f else 1f }) {
        StudioRing(size = size, turning = turning)
    }
}

/**
 * The opening screen: the ring alone in the middle, exactly where the system's own splash screen
 * leaves it. Once [ready] the page shows through, and the ring moves to its place there if that
 * page has one ([landsOnPage]).
 */
@Composable
fun StudioOpening(ready: Boolean, landsOnPage: Boolean, onDone: () -> Unit, modifier: Modifier = Modifier) {
    val ring = LocalStudioRing.current
    val motion = DreaminaTheme.motion
    val colors = DreaminaTheme.colors
    val cover = remember { Animatable(1f) }
    val at = remember { Animatable(0f) }
    var lands by remember { mutableStateOf(false) }
    var middle by remember { mutableStateOf(Offset.Zero) }
    DisposableEffect(ring) {
        ring.opening = true
        onDispose { ring.opening = false }
    }
    LaunchedEffect(ready) {
        if (!ready) return@LaunchedEffect
        if (motion.on) {
            // The page below has only just been put there, and its ring needs a moment to find its place.
            repeat(2) { withFrameNanos {} }
            if (landsOnPage) repeat(4) { if (ring.landing == null) withFrameNanos {} }
            lands = ring.landing?.isAttached == true
            // The ring sets off first, so that it is out of the way when the words show.
            launch { cover.animateTo(0f, motion.appear(if (lands) 110 else 0)) }
            if (lands) at.animateTo(1f, motion.page(0.002f)) else at.animateTo(1f, motion.appear())
        }
        onDone()
    }
    Box(
        modifier.fillMaxSize().onPlaced { middle = it.boundsInWindow().center }.semantics { contentDescription = "正在打开" },
        contentAlignment = Alignment.Center,
    ) {
        Box(Modifier.fillMaxSize().graphicsLayer { alpha = cover.value }.background(colors.bg))
        StudioRing(
            Modifier.graphicsLayer {
                val t = at.value
                val place: Rect? = ring.landing?.takeIf { lands && it.isAttached }?.boundsInWindow()
                if (place != null) {
                    val s = lerp(1f, place.width / size.width, t)
                    scaleX = s
                    scaleY = s
                    translationX = (place.center.x - middle.x) * t
                    translationY = (place.center.y - middle.y) * t
                } else {
                    alpha = cover.value
                }
            },
            size = OpeningSize,
        )
        // Without movement nothing else says that the app is at work.
        if (!motion.on) {
            Text(
                "正在打开…", modifier = Modifier.offset(y = 64.dp),
                style = MaterialTheme.typography.bodySmall, color = colors.muted,
            )
        }
    }
}
