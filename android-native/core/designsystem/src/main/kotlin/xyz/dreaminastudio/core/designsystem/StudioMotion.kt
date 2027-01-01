package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.EnterExitState
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.SizeTransform
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutLinearInEasing
import androidx.compose.animation.core.FiniteAnimationSpec
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.VisibilityThreshold
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.IndicationNodeFactory
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.FocusInteraction
import androidx.compose.foundation.interaction.HoverInteraction
import androidx.compose.foundation.interaction.InteractionSource
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.foundation.lazy.grid.LazyGridItemScope
import androidx.compose.foundation.lazy.staggeredgrid.LazyStaggeredGridItemScope
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.minimumInteractiveComponentSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawscope.ContentDrawScope
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.Measurable
import androidx.compose.ui.layout.MeasureResult
import androidx.compose.ui.layout.MeasureScope
import androidx.compose.ui.node.DelegatableNode
import androidx.compose.ui.node.DrawModifierNode
import androidx.compose.ui.node.LayoutModifierNode
import androidx.compose.ui.node.ModifierNodeElement
import androidx.compose.ui.platform.InspectorInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * The one set of movements. Anything a finger can interrupt is a spring, which carries its speed
 * into the next target; plain fades are short tweens. With motion off (in 外观, or animations
 * removed in the system settings) everything jumps to its end.
 */
@Immutable
class StudioMotion private constructor(val on: Boolean) {
    /** Pills, thumbs and other small things that travel. Settles with a hint of life. */
    fun <T> slide(threshold: T? = null): FiniteAnimationSpec<T> = if (on) spring(0.8f, 560f, threshold) else snap()

    /** Pages, the drawer and the viewer. Fast off the mark, no overshoot. */
    fun <T> page(threshold: T? = null): FiniteAnimationSpec<T> = if (on) spring(1f, 380f, threshold) else snap()

    /** Things that change size or shape: the input box, cards that open. */
    fun <T> morph(threshold: T? = null): FiniteAnimationSpec<T> = if (on) spring(0.9f, 480f, threshold) else snap()

    fun <T> tint(): FiniteAnimationSpec<T> = if (on) tween(170) else snap()
    fun <T> appear(delay: Int = 0): FiniteAnimationSpec<T> = if (on) tween(200, delay, LinearOutSlowInEasing) else snap()
    fun <T> vanish(): FiniteAnimationSpec<T> = if (on) tween(110, easing = FastOutLinearInEasing) else snap()

    /** For text making way for other text in the same spot: gone before the new one can be read. */
    private fun <T> clear(): FiniteAnimationSpec<T> = tween(80)

    /** Starts just above nothing: a screen reader would take a page that begins at zero for hidden, and keep doing so. */
    fun come(delay: Int = 0): EnterTransition = fadeIn(appear(delay), initialAlpha = Barely)

    private fun enter(make: () -> EnterTransition) = if (on) make() else EnterTransition.None
    private fun exit(make: () -> ExitTransition) = if (on) make() else ExitTransition.None
    private val offset = IntOffset.VisibilityThreshold
    private val size = IntSize.VisibilityThreshold

    /** From below and back down: floating buttons, notes at the bottom. */
    val rise = enter { come() + slideInVertically(slide(offset)) { it / 2 } }
    val sink = exit { fadeOut(vanish()) + slideOutVertically(page(offset)) { it / 2 } }

    /** From above and back up: banners. */
    val drop = enter { come() + slideInVertically(slide(offset)) { -it / 2 } }
    val lift = exit { fadeOut(vanish()) + slideOutVertically(page(offset)) { -it / 2 } }

    /** In place, for small round things. */
    val pop = enter { come() + scaleIn(slide(), initialScale = 0.7f) }
    val unpop = exit { fadeOut(vanish()) + scaleOut(vanish(), targetScale = 0.8f) }

    /** Pushes what is below it down, and gives the room back. */
    val unfold = enter { expandVertically(morph(size), Alignment.Top) + come(40) }
    val fold = exit { shrinkVertically(morph(size), Alignment.Top) + fadeOut(vanish()) }

    val show = enter { come() }
    val hide = exit { fadeOut(vanish()) }

    /** Between neighbours, such as the tabs: the old page goes at once, the new one comes from its side. */
    fun sideways(forward: Boolean): ContentTransform {
        val way = if (forward) 1 else -1
        return ContentTransform(
            enter { come(50) + slideInHorizontally(page(offset)) { way * it / 10 } },
            exit { fadeOut(clear()) + slideOutHorizontally(page(offset)) { -way * it / 24 } },
            sizeTransform = null,
        )
    }

    /** Into something and back out of it: a folder, a report. */
    fun deeper(inwards: Boolean): ContentTransform {
        val way = if (inwards) 1 else -1
        return ContentTransform(
            enter { come(50) + slideInHorizontally(page(offset)) { way * it / 4 } },
            exit { fadeOut(clear()) + slideOutHorizontally(page(offset)) { -way * it / 6 } },
            targetContentZIndex = if (inwards) 1f else 0f,
            sizeTransform = null,
        )
    }

    /** One state for another in the same place. */
    fun through(): ContentTransform =
        ContentTransform(
            enter { come(60) + scaleIn(appear(60), initialScale = 0.97f) }, exit { fadeOut(clear()) }, sizeTransform = null,
        )

    internal companion object {
        val On = StudioMotion(true)
        val Off = StudioMotion(false)
    }
}

/**
 * Where a tab page stands while it comes or goes. Its grey page and white panel stay put, so
 * nothing flashes; only what is on them fades and slides.
 */
@Stable
class StudioPageFade internal constructor(
    private val backdrop: State<Float>,
    private val content: State<Float>,
    private val shift: State<Float>,
) {
    internal val frame = Modifier.graphicsLayer { alpha = backdrop.value.coerceAtLeast(Barely) }
    internal val inside = Modifier.graphicsLayer {
        alpha = content.value.coerceAtLeast(Barely)
        translationX = shift.value * density
    }
}

internal val LocalStudioPageFade = staticCompositionLocalOf<StudioPageFade?> { null }

/** The pages behind the tab bar. The new one comes from the side its tab is on. */
@Composable
fun <T : Comparable<T>> StudioTabs(selected: T, modifier: Modifier = Modifier, content: @Composable (T) -> Unit) {
    val motion = DreaminaTheme.motion
    val seeThrough = DreaminaTheme.colors.overWallpaper
    // The tab shown last and the side the new one lies on.
    val last = remember { arrayOf<Any?>(selected) }
    val side = remember { intArrayOf(1) }
    @Suppress("UNCHECKED_CAST")
    if (last[0] != selected) {
        side[0] = if (selected > last[0] as T) 1 else -1
        last[0] = selected
    }
    AnimatedContent(
        targetState = selected, modifier = modifier,
        // The pages do their own fading, see StudioPage. The old one waits underneath until that is done.
        transitionSpec = { ContentTransform(EnterTransition.None, ExitTransition.None, sizeTransform = null) },
        label = "tab",
    ) { page ->
        val way = side[0]
        val backdrop = transition.animateFloat({ if (motion.on) tween(120) else snap() }, label = "backdrop") { state ->
            if (state == EnterExitState.Visible || (state == EnterExitState.PostExit && !seeThrough)) 1f else 0f
        }
        val inside = transition.animateFloat(
            { if (targetState == EnterExitState.Visible) motion.appear(50) else if (motion.on) tween(80) else snap() }, label = "inside",
        ) { if (it == EnterExitState.Visible) 1f else 0f }
        val shift = transition.animateFloat({ motion.page(0.1f) }, label = "shift") { state ->
            when (state) {
                EnterExitState.PreEnter -> way * 36f
                EnterExitState.Visible -> 0f
                EnterExitState.PostExit -> way * -16f
            }
        }
        val fade = remember(backdrop, inside, shift) { StudioPageFade(backdrop, inside, shift) }
        CompositionLocalProvider(LocalStudioPageFade provides fade) { content(page) }
    }
}

private const val Barely = 0.01f

/** Swaps one state of a page for another with a quiet cross-fade. */
@Composable
fun <T> StudioSwap(
    state: T,
    modifier: Modifier = Modifier,
    contentAlignment: Alignment = Alignment.TopStart,
    key: (T) -> Any? = { it },
    content: @Composable (T) -> Unit,
) {
    val motion = DreaminaTheme.motion
    AnimatedContent(
        targetState = state, modifier = modifier, transitionSpec = { motion.through() },
        contentAlignment = contentAlignment, contentKey = key, label = "swap",
    ) { content(it) }
}

/** A short text whose length may change, such as a button label: the room it takes moves along. */
@Composable
fun <T> StudioMorph(
    state: T,
    modifier: Modifier = Modifier,
    contentAlignment: Alignment = Alignment.Center,
    content: @Composable (T) -> Unit,
) {
    val motion = DreaminaTheme.motion
    AnimatedContent(
        targetState = state, modifier = modifier,
        transitionSpec = {
            (if (motion.on) motion.come(40) togetherWith fadeOut(motion.vanish()) else EnterTransition.None togetherWith ExitTransition.None)
                .using(SizeTransform(clip = false) { _, _ -> motion.morph(IntSize.VisibilityThreshold) })
        },
        contentAlignment = contentAlignment, label = "morph",
    ) { content(it) }
}

/** Shows [value] while there is one. The last one stays on the page while it leaves. */
@Composable
fun <T : Any> StudioReveal(
    value: T?,
    modifier: Modifier = Modifier,
    enter: EnterTransition = DreaminaTheme.motion.unfold,
    exit: ExitTransition = DreaminaTheme.motion.fold,
    content: @Composable (T) -> Unit,
) {
    val last = remember { arrayOfNulls<Any>(1) }
    if (value != null) last[0] = value
    AnimatedVisibility(visible = value != null, modifier = modifier, enter = enter, exit = exit) {
        @Suppress("UNCHECKED_CAST")
        (last[0] as T?)?.let { content(it) }
    }
}

/** The small arrow of something that opens: it turns over instead of changing into another. */
@Composable
fun StudioTurnArrow(open: Boolean, modifier: Modifier = Modifier, size: Dp = 16.dp, tint: Color = DreaminaTheme.colors.muted) {
    val turn = animateFloatAsState(if (open) 180f else 0f, DreaminaTheme.motion.morph(), label = "turn")
    Icon(StudioIcons.ExpandMore, contentDescription = null, modifier = modifier.size(size).graphicsLayer { rotationZ = turn.value }, tint = tint)
}

/** An icon that shrinks away and comes back as another when it changes. */
@Composable
fun StudioSwapIcon(icon: ImageVector, size: Dp, tint: Color, modifier: Modifier = Modifier) {
    val motion = DreaminaTheme.motion
    var shown by remember { mutableStateOf(icon) }
    val at = remember { Animatable(1f) }
    LaunchedEffect(icon, motion) {
        if (icon != shown) {
            at.animateTo(0f, if (motion.on) tween(70) else snap())
            shown = icon
        }
        if (at.value < 1f) at.animateTo(1f, motion.slide())
    }
    Icon(
        shown, contentDescription = null, tint = tint,
        modifier = modifier.size(size).graphicsLayer {
            val v = at.value
            alpha = v.coerceIn(0f, 1f)
            scaleX = 0.5f + 0.5f * v
            scaleY = scaleX
        },
    )
}

/** Text or a card that grows and shrinks in place, such as a shortened text shown in full. */
@Composable
fun Modifier.studioResize(): Modifier {
    val motion = DreaminaTheme.motion
    return if (motion.on) animateContentSize(motion.morph(IntSize.VisibilityThreshold)) else this
}

// ---------- Lists ----------

private fun studioItemSpecs(motion: StudioMotion) = Triple(
    motion.appear<Float>(60), spring(0.9f, 420f, IntOffset.VisibilityThreshold), motion.vanish<Float>(),
)

/** Rows fade in, make room for each other and close the gap they leave. */
@Composable
fun LazyItemScope.studioItem(): Modifier {
    val motion = DreaminaTheme.motion
    if (!motion.on) return Modifier
    val (come, move, go) = studioItemSpecs(motion)
    return Modifier.animateItem(come, move, go)
}

@Composable
fun LazyGridItemScope.studioItem(): Modifier {
    val motion = DreaminaTheme.motion
    if (!motion.on) return Modifier
    val (come, move, go) = studioItemSpecs(motion)
    return Modifier.animateItem(come, move, go)
}

@Composable
fun LazyStaggeredGridItemScope.studioItem(): Modifier {
    val motion = DreaminaTheme.motion
    if (!motion.on) return Modifier
    val (come, move, go) = studioItemSpecs(motion)
    return Modifier.animateItem(come, move, go)
}

/** New content settles upwards into place once, the first time it is shown. */
@Composable
fun Modifier.studioArrive(enabled: Boolean = true, rise: Dp = 10.dp): Modifier {
    val motion = DreaminaTheme.motion
    val at = remember { Animatable(if (enabled && motion.on) 0f else 1f) }
    LaunchedEffect(Unit) { if (at.value < 1f) at.animateTo(1f, spring(1f, 300f)) }
    return graphicsLayer {
        alpha = at.value.coerceAtLeast(Barely)
        translationY = (1f - at.value) * rise.toPx()
    }
}

// ---------- Presses ----------

/**
 * What a touch looks like everywhere: the surface tints the moment it is touched and lets go
 * slowly. Replaces the stock ripple.
 */
internal class StudioPressLight(private val color: Color, private val on: Boolean) : IndicationNodeFactory {
    override fun create(interactionSource: InteractionSource): DelegatableNode = PressLightNode(interactionSource, color, on)
    override fun equals(other: Any?) = other is StudioPressLight && other.color == color && other.on == on
    override fun hashCode() = color.hashCode() * 31 + on.hashCode()
}

private class PressLightNode(
    private val interactions: InteractionSource,
    private val color: Color,
    private val on: Boolean,
) : Modifier.Node(), DrawModifierNode {
    private val light = Animatable(0f)

    override fun onAttach() {
        coroutineScope.launch {
            var presses = 0
            var focuses = 0
            var hovers = 0
            var run: Job? = null
            interactions.interactions.collect { event ->
                var released = false
                when (event) {
                    is PressInteraction.Press -> presses++
                    is PressInteraction.Release, is PressInteraction.Cancel -> { presses--; released = true }
                    is FocusInteraction.Focus -> focuses++
                    is FocusInteraction.Unfocus -> focuses--
                    is HoverInteraction.Enter -> hovers++
                    is HoverInteraction.Exit -> hovers--
                }
                val level = if (presses > 0) 1f else if (focuses > 0) 0.8f else if (hovers > 0) 0.5f else 0f
                run?.cancel()
                run = launch {
                    when {
                        !on -> light.snapTo(level)
                        level > light.value -> light.animateTo(level, tween(70))
                        else -> {
                            // A quick tap lets go before the tint is in: show it anyway.
                            if (released && light.value < 0.7f) light.animateTo(1f, tween(50))
                            light.animateTo(level, tween(300, easing = LinearOutSlowInEasing))
                        }
                    }
                }
            }
        }
    }

    override fun ContentDrawScope.draw() {
        drawContent()
        if (light.value > 0f) drawRect(color.copy(alpha = color.alpha * light.value))
    }
}

/** The tint for a surface whose text is [ink]: dark on light surfaces, light on dark ones. */
internal fun studioPressTint(ink: Color): Color = ink.copy(alpha = if (ink.luminance() > 0.5f) 0.16f else 0.075f)

/** Gives a little under the finger and springs back. */
fun Modifier.studioGive(interactions: InteractionSource, to: Float, enabled: Boolean = true): Modifier =
    this then GiveElement(interactions, if (enabled) to else 1f)

private data class GiveElement(val interactions: InteractionSource, val to: Float) : ModifierNodeElement<GiveNode>() {
    override fun create() = GiveNode(interactions, to)
    override fun update(node: GiveNode) = node.update(interactions, to)
    override fun InspectorInfo.inspectableProperties() { name = "studioGive" }
}

private class GiveNode(private var interactions: InteractionSource, private var to: Float) : Modifier.Node(), LayoutModifierNode {
    private val scale = Animatable(1f)
    private var watching: Job? = null

    fun update(interactions: InteractionSource, to: Float) {
        this.to = to
        if (interactions != this.interactions) {
            this.interactions = interactions
            watch()
        }
    }

    override fun onAttach() = watch()

    private fun watch() {
        watching?.cancel()
        watching = coroutineScope.launch {
            var presses = 0
            var run: Job? = null
            interactions.interactions.collect { event ->
                when (event) {
                    is PressInteraction.Press -> {
                        presses++
                        run?.cancel()
                        run = launch { scale.animateTo(to, spring(1f, 1500f)) }
                    }
                    is PressInteraction.Release, is PressInteraction.Cancel -> {
                        presses = (presses - 1).coerceAtLeast(0)
                        if (presses == 0) {
                            run?.cancel()
                            run = launch {
                                val seen = (1f + to) / 2f
                                if (scale.value > seen) scale.animateTo(seen, tween(45))
                                scale.animateTo(1f, spring(0.5f, 520f))
                            }
                        }
                    }
                }
            }
        }
    }

    override fun MeasureScope.measure(measurable: Measurable, constraints: Constraints): MeasureResult {
        val placeable = measurable.measure(constraints)
        return layout(placeable.width, placeable.height) {
            placeable.placeWithLayer(0, 0) {
                scaleX = scale.value
                scaleY = scale.value
            }
        }
    }
}

/**
 * A shape that takes taps. It tints at once, gives a little, and changes of color, such as
 * switching between available and not, fade over.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun StudioTap(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    shape: Shape = RectangleShape,
    color: Color = Color.Transparent,
    contentColor: Color = DreaminaTheme.colors.ink,
    border: BorderStroke? = null,
    shadowElevation: Dp = 0.dp,
    give: Float = 0.95f,
    role: Role? = Role.Button,
    onLongClick: (() -> Unit)? = null,
    interactionSource: MutableInteractionSource? = null,
    content: @Composable () -> Unit,
) {
    val motion = DreaminaTheme.motion
    val interactions = interactionSource ?: remember { MutableInteractionSource() }
    val fill by animateColorAsState(color, motion.tint(), label = "tapFill")
    val ink by animateColorAsState(contentColor, motion.tint(), label = "tapInk")
    val light = remember(contentColor, motion) { StudioPressLight(studioPressTint(contentColor), motion.on) }
    CompositionLocalProvider(LocalContentColor provides ink) {
        Box(
            modifier = modifier
                .minimumInteractiveComponentSize()
                .studioGive(interactions, give, enabled && motion.on)
                .then(
                    if (shadowElevation > 0.dp) {
                        Modifier.graphicsLayer { this.shadowElevation = shadowElevation.toPx(); this.shape = shape; clip = false }
                    } else Modifier,
                )
                .then(if (border != null) Modifier.border(border, shape) else Modifier)
                .background(fill, shape)
                .clip(shape)
                .then(
                    if (onLongClick == null) {
                        Modifier.clickable(interactions, light, enabled, role = role, onClick = onClick)
                    } else {
                        Modifier.combinedClickable(interactions, light, enabled, role = role, onLongClick = onLongClick, onClick = onClick)
                    },
                ),
            propagateMinConstraints = true,
        ) { content() }
    }
}
