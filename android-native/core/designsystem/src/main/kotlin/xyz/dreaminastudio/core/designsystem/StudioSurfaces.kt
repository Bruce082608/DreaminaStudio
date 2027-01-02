package xyz.dreaminastudio.core.designsystem

import androidx.activity.BackEventCompat
import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutLinearInEasing
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.util.lerp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.window.PopupProperties
import kotlin.math.roundToInt
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Fill for fields, chips and quiet buttons. White on a grey sheet, light grey on a white panel. */
val LocalStudioFill = staticCompositionLocalOf { Color.Unspecified }

@Composable
fun studioFill(): Color {
    val fill = LocalStudioFill.current
    return if (fill == Color.Unspecified) DreaminaTheme.colors.surfaceSoft else fill
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Modifier.quietClick(onClick: () -> Unit, onLongClick: (() -> Unit)? = null): Modifier =
    if (onLongClick == null) clickable(onClick = onClick) else combinedClickable(onClick = onClick, onLongClick = onLongClick)

// ---------- Menu ----------

/** Below the button if there is room, above it if not; lined up with the side that fits. */
private class MenuPosition(
    private val offset: IntOffset,
    private val margin: Int,
    private val onPlaced: (TransformOrigin) -> Unit,
) : PopupPositionProvider {
    override fun calculatePosition(
        anchorBounds: IntRect, windowSize: IntSize, layoutDirection: LayoutDirection, popupContentSize: IntSize,
    ): IntOffset {
        val room = (windowSize.width - popupContentSize.width).coerceAtLeast(0)
        val startX = anchorBounds.left + offset.x
        val endX = anchorBounds.right - popupContentSize.width + offset.x
        val x = if (startX in 0..room) startX else if (endX in 0..room) endX else startX.coerceIn(0, room)
        val below = anchorBounds.bottom + offset.y
        val above = anchorBounds.top - popupContentSize.height + offset.y
        val fitsBelow = below + popupContentSize.height <= windowSize.height - margin
        val y = if (fitsBelow || above < margin) below.coerceIn(0, (windowSize.height - popupContentSize.height).coerceAtLeast(0)) else above
        val pivot = (anchorBounds.center.x - x) / popupContentSize.width.coerceAtLeast(1).toFloat()
        onPlaced(TransformOrigin(pivot.coerceIn(0f, 1f), if (y >= anchorBounds.center.y) 0f else 1f))
        return IntOffset(x, y)
    }
}

/** The rounded white menu that grows out of the button it belongs to. */
@Composable
fun StudioMenu(
    expanded: Boolean,
    onDismissRequest: () -> Unit,
    modifier: Modifier = Modifier,
    width: Dp = 218.dp,
    offset: DpOffset = DpOffset(0.dp, 5.dp),
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.motion
    val density = LocalDensity.current
    val at = remember { Animatable(0f) }
    val visible by remember { derivedStateOf { at.value > 0f } }
    LaunchedEffect(expanded, motion) {
        if (expanded) {
            at.animateTo(1f, if (motion.on) spring(0.78f, 480f, 0.001f) else snap())
        } else {
            at.animateTo(0f, if (motion.on) tween(130, easing = FastOutLinearInEasing) else snap())
        }
    }
    if (!expanded && !visible) return
    var origin by remember { mutableStateOf(TransformOrigin(0f, 1f)) }
    val position = remember(offset, density) {
        with(density) { MenuPosition(IntOffset(offset.x.roundToPx(), offset.y.roundToPx()), 24.dp.roundToPx()) { origin = it } }
    }
    val shape = RoundedCornerShape(28.dp)
    Popup(popupPositionProvider = position, onDismissRequest = onDismissRequest, properties = PopupProperties(focusable = expanded)) {
        Surface(
            modifier = Modifier.graphicsLayer {
                val v = at.value
                alpha = (v * 2.2f).coerceIn(0f, 1f)
                scaleX = 0.5f + 0.5f * v
                scaleY = scaleX
                transformOrigin = origin
                // Fades each part by itself, so the shadow is not cut off at the edge of a layer.
                compositingStrategy = CompositingStrategy.ModulateAlpha
                // Only once the menu is solid: a shadow shows through anything lighter.
                shadowElevation = 8.dp.toPx() * ((v - 0.5f) / 0.5f).coerceIn(0f, 1f)
                this.shape = shape
            },
            shape = shape,
            color = colors.surfaceElevated,
            border = BorderStroke(1.2.dp, colors.line),
        ) {
            Column(modifier.width(width).verticalScroll(rememberScrollState()).padding(vertical = 8.dp), content = content)
        }
    }
}

@Composable
fun StudioMenuItem(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    selected: Boolean = false,
    danger: Boolean = false,
    enabled: Boolean = true,
    note: String? = null,
) {
    val colors = DreaminaTheme.colors
    val tint = when {
        !enabled -> colors.faint.copy(alpha = 0.6f)
        danger -> colors.danger
        else -> colors.ink
    }
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clickable(enabled = enabled, onClick = onClick)
            .padding(start = if (icon != null) 18.dp else 20.dp, end = 18.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp), tint = tint)
            Spacer(Modifier.width(10.dp))
        }
        Text(
            text = text,
            modifier = Modifier.weight(1f),
            style = MaterialTheme.typography.bodyMedium,
            color = tint,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (!note.isNullOrBlank()) {
            Spacer(Modifier.width(8.dp))
            Text(note, style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1)
        }
        if (selected) {
            Spacer(Modifier.width(8.dp))
            Icon(StudioIcons.Check, contentDescription = "已选", modifier = Modifier.size(18.dp), tint = colors.brandInk)
        }
    }
}

@Composable
fun StudioMenuDivider() {
    Box(
        Modifier.padding(horizontal = 17.dp, vertical = 6.dp).fillMaxWidth().height(1.dp)
            .background(DreaminaTheme.colors.line),
    )
}

// ---------- Dialog ----------

/** A short question with one clear action. */
@Composable
fun StudioDialog(
    title: String,
    onDismissRequest: () -> Unit,
    confirmText: String,
    onConfirm: () -> Unit,
    modifier: Modifier = Modifier,
    text: String? = null,
    danger: Boolean = false,
    confirmEnabled: Boolean = true,
    dismissText: String? = "取消",
    content: (@Composable ColumnScope.() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Dialog(onDismissRequest = onDismissRequest) {
        StudioDialogMotion()
        Surface(
            modifier = modifier.fillMaxWidth().widthIn(max = 360.dp),
            shape = RoundedCornerShape(28.dp),
            color = colors.surfaceElevated,
        ) {
            Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 22.dp, bottom = 16.dp)) {
                Text(title, style = MaterialTheme.typography.titleLarge, color = colors.ink)
                if (!text.isNullOrBlank()) {
                    Spacer(Modifier.height(8.dp))
                    Text(text, style = MaterialTheme.typography.bodyMedium, color = colors.muted)
                }
                if (content != null) {
                    Spacer(Modifier.height(14.dp))
                    Column(Modifier.heightIn(max = 380.dp).verticalScroll(rememberScrollState()), content = content)
                }
                Spacer(Modifier.height(20.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    if (dismissText != null) {
                        StudioPillButton(
                            dismissText, onDismissRequest, Modifier.weight(1f), container = colors.surfaceSubtle, contentColor = colors.ink,
                        )
                    }
                    StudioPillButton(
                        confirmText, onConfirm, Modifier.weight(1f), enabled = confirmEnabled,
                        container = if (danger) colors.danger else colors.ink,
                        contentColor = if (danger) (if (colors.isDark) colors.onInk else Color.White) else colors.onInk,
                    )
                }
            }
        }
    }
}

/** Capsule button, 48dp high. Black by default. */
@Composable
fun StudioPillButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    container: Color = DreaminaTheme.colors.ink,
    contentColor: Color = DreaminaTheme.colors.onInk,
    icon: ImageVector? = null,
    height: Dp = 48.dp,
) {
    val colors = DreaminaTheme.colors
    StudioTap(
        onClick = onClick,
        modifier = modifier.heightIn(min = height),
        enabled = enabled,
        shape = CircleShape,
        color = if (enabled) container else colors.surfaceSubtle,
        contentColor = if (enabled) contentColor else colors.faint,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 18.dp),
            horizontalArrangement = Arrangement.spacedBy(7.dp, Alignment.CenterHorizontally),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (icon != null) Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp))
            StudioMorph(text) {
                Text(it, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** The small capsule inside the composer: current model, ratio, effort and the like. */
@Composable
fun StudioInnerPill(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    description: String? = null,
    strong: Boolean = false,
    opensMenu: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    StudioTap(
        onClick = onClick,
        modifier = modifier.height(36.dp).then(if (description != null) Modifier.semantics { contentDescription = description } else Modifier),
        shape = CircleShape,
        color = if (strong) colors.brandSoft else colors.surfaceSoft,
        contentColor = if (strong) colors.brandInk else colors.ink,
    ) {
        Row(
            modifier = Modifier.padding(start = if (icon == null) 16.dp else 12.dp, end = if (opensMenu) 11.dp else 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(if (icon != null) 6.dp else 3.dp),
        ) {
            if (icon != null) Icon(icon, contentDescription = null, modifier = Modifier.size(17.dp), tint = if (strong) colors.brandInk else colors.ink)
            StudioMorph(text, Modifier.weight(1f, fill = false)) {
                Text(
                    it, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal),
                    color = LocalContentColor.current, maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
            if (opensMenu) Icon(StudioIcons.ExpandMore, contentDescription = null, modifier = Modifier.size(16.dp), tint = colors.muted)
        }
    }
}

/** 36dp round control inside the composer. */
@Composable
fun StudioInnerButton(
    icon: ImageVector,
    description: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    primary: Boolean = false,
    dot: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    StudioRoundButton(
        icon = icon,
        description = description,
        onClick = onClick,
        modifier = modifier,
        enabled = enabled,
        dot = dot,
        container = when {
            primary && enabled -> colors.ink
            primary -> colors.lineHover
            else -> colors.surfaceSoft
        },
        tint = if (primary) colors.onInk else colors.ink,
        size = 36.dp,
        iconSize = 19.dp,
    )
}

// ---------- On pictures and video ----------

/** 44dp capsule on media. The main action is white, the rest are dark glass. */
@Composable
fun StudioMediaAction(
    label: String,
    icon: ImageVector,
    modifier: Modifier = Modifier,
    primary: Boolean = false,
    loading: Boolean = false,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val ink = if (primary) Color(0xFF181818) else Color.White
    StudioTap(
        onClick = onClick,
        enabled = !loading,
        modifier = modifier.height(44.dp),
        shape = CircleShape,
        color = if (primary) Color.White else colors.surfaceGlass,
        contentColor = ink,
    ) {
        Row(
            modifier = Modifier.padding(start = 14.dp, end = 17.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp, Alignment.CenterHorizontally),
        ) {
            if (loading) {
                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 1.8.dp, color = ink)
            } else {
                StudioSwapIcon(icon, 18.dp, ink)
            }
            StudioMorph(label) { Text(it, style = MaterialTheme.typography.labelLarge, color = ink, maxLines = 1) }
        }
    }
}

// ---------- Composer ----------

/**
 * One input box. At rest it is a 56dp capsule with every control on one line; while writing it
 * grows into a card with the text on top and the controls below. The two are one shape in
 * motion: the field slides up, [mover] travels from the right to the left, and the controls that
 * only the card has fade in. The field keeps its place in the composition, so focus and the
 * cursor are never lost.
 */
@Composable
fun StudioComposerFrame(
    expanded: Boolean,
    modifier: Modifier = Modifier,
    header: (@Composable () -> Unit)? = null,
    leading: @Composable () -> Unit,
    field: @Composable () -> Unit,
    /** Card only, left of [mover]. */
    before: @Composable () -> Unit = {},
    /** Always there: beside the send button at rest, next to the other controls in the card. */
    mover: @Composable () -> Unit = {},
    /** Card only, right of [mover]. */
    after: @Composable () -> Unit = {},
    /** Card only, left of the send button. */
    extra: @Composable () -> Unit = {},
    send: @Composable () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.motion
    val shape = RoundedCornerShape(28.dp)
    val open by animateFloatAsState(if (expanded) 1f else 0f, motion.morph(0.0005f), label = "composer")
    val headed by animateFloatAsState(if (header != null) 1f else 0f, motion.morph(0.001f), label = "composerHeader")
    // A new line of text moves the controls down instead of making them jump.
    var textHeight by remember { mutableIntStateOf(0) }
    val textRoom by animateFloatAsState(textHeight.toFloat(), motion.morph(0.5f), label = "composerText")
    var lastHeader by remember { mutableStateOf(header) }
    if (header != null) lastHeader = header
    Column(
        modifier = modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (colors.isDark) 0.dp else 10.dp, shape = shape,
                ambientColor = Color.Black.copy(alpha = 0.10f), spotColor = Color.Black.copy(alpha = 0.10f),
            )
            .background(colors.composer, shape)
            .then(Modifier.studioOutline(colors.composerLine, 28.dp)),
    ) {
        AnimatedVisibility(header != null, enter = motion.unfold, exit = motion.fold) { lastHeader?.invoke() }
        Layout(
            contents = listOf(
                { Box { leading() } },
                { Box(Modifier.fillMaxWidth().onSizeChanged { textHeight = it.height }) { field() } },
                { Box { before() } },
                { Box { mover() } },
                { Box { after() } },
                { Box { extra() } },
                { Box { send() } },
            ),
        ) { slots, constraints ->
            val p = open.coerceIn(0f, 1f)
            val width = constraints.maxWidth
            val loose = constraints.copy(minWidth = 0, minHeight = 0)
            val inset = 10.dp.roundToPx()
            val lead = slots[0].first().measure(loose)
            val move = slots[3].first().measure(loose)
            val tail = slots[6].first().measure(loose)
            val moveRoom = if (move.width > 0) move.width + 12.dp.roundToPx() else 0

            val gap = 14.dp.roundToPx()
            val side = 16.dp.roundToPx()
            val narrow = width - inset * 2 - lead.width - gap - moveRoom - tail.width - 12.dp.roundToPx()
            val text = slots[1].first().measure(loose.copy(maxWidth = (if (expanded) width - side * 2 else narrow).coerceAtLeast(0)))

            // The controls of the card take no room, and are not there to touch, until it opens.
            fun inCard(slot: Int, room: Int) =
                if (p > 0f) slots[slot].first().measure(loose.copy(maxWidth = room.coerceAtLeast(0))) else null
            val small = 6.dp.roundToPx()
            val leftX = inset + lead.width + 8.dp.roundToPx()
            val afterMove = inCard(4, width)
            val extras = inCard(5, width)
            val rightOfCard = width - inset - tail.width - (extras?.width?.takeIf { it > 0 }?.plus(12.dp.roundToPx()) ?: 0)
            val taken = move.width + small + (afterMove?.width?.takeIf { it > 0 }?.plus(small) ?: 0)
            val beforeMove = inCard(2, rightOfCard - leftX - taken - 8.dp.roundToPx())

            val restHeight = maxOf(56.dp.roundToPx(), (if (expanded) 0 else text.height) + 20.dp.roundToPx())
            val top = lerp(14.dp.toPx(), 8.dp.toPx(), headed).roundToInt()
            val lines = if (textHeight == 0) text.height.toFloat() else textRoom
            val controlsY = top + maxOf(lines.roundToInt(), 25.dp.roundToPx()) + 18.dp.roundToPx()
            val rowHeight = maxOf(lead.height, tail.height)
            val cardHeight = controlsY + rowHeight + inset
            val height = lerp(restHeight, cardHeight, p)

            fun between(rest: Int, card: Int) = lerp(rest, card, p)
            layout(width, height) {
                fun rowY(h: Int) = between((restHeight - h) / 2, controlsY + (rowHeight - h) / 2)
                text.place(between(inset + lead.width + gap, side), between((restHeight - text.height) / 2, top))
                lead.place(inset, rowY(lead.height))
                tail.place(width - inset - tail.width, rowY(tail.height))
                val beforeWidth = beforeMove?.width?.takeIf { it > 0 }?.plus(small) ?: 0
                move.place(between(width - inset - tail.width - moveRoom, leftX + beforeWidth), rowY(move.height))
                val seen = ((p - 0.35f) / 0.65f).coerceIn(0f, 1f)
                beforeMove?.placeWithLayer(leftX, rowY(beforeMove.height)) { alpha = seen }
                afterMove?.placeWithLayer(leftX + beforeWidth + move.width + small, rowY(afterMove.height)) { alpha = seen }
                extras?.placeWithLayer(width - inset - tail.width - 12.dp.roundToPx() - extras.width, rowY(extras.height)) { alpha = seen }
            }
        }
    }
}

/** Hairline drawn inside the edge, so it does not change the measured size. */
fun Modifier.studioOutline(color: Color, corner: Dp, width: Dp = 1.dp): Modifier = drawWithContent {
    drawContent()
    val stroke = width.toPx()
    drawRoundRect(
        color = color,
        topLeft = androidx.compose.ui.geometry.Offset(stroke / 2, stroke / 2),
        size = androidx.compose.ui.geometry.Size(size.width - stroke, size.height - stroke),
        cornerRadius = androidx.compose.ui.geometry.CornerRadius(corner.toPx() - stroke / 2),
        style = androidx.compose.ui.graphics.drawscope.Stroke(stroke),
    )
}

// ---------- Search ----------

@Composable
fun StudioSearchField(
    query: String,
    onQueryChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    placeholder: String = "搜索",
    autoFocus: Boolean = false,
    container: Color = DreaminaTheme.colors.control,
    onSearch: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val focus = remember { FocusRequester() }
    if (autoFocus) LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    Row(
        modifier = modifier.height(44.dp).background(container, CircleShape).padding(start = 16.dp, end = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(StudioIcons.Search, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted)
        Spacer(Modifier.width(9.dp))
        Box(Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
            if (query.isEmpty()) {
                Text(placeholder, style = MaterialTheme.typography.bodyLarge, color = colors.faint, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            BasicTextField(
                value = query,
                onValueChange = onQueryChange,
                modifier = Modifier.fillMaxWidth().focusRequester(focus).semantics { contentDescription = placeholder },
                singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink),
                cursorBrush = SolidColor(colors.ink),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { onSearch?.invoke(); defaultKeyboardAction(ImeAction.Done) }),
            )
        }
        if (query.isNotEmpty()) {
            Box(
                Modifier.size(32.dp).clip(CircleShape).clickable { onQueryChange("") }.semantics { contentDescription = "清空" },
                contentAlignment = Alignment.Center,
            ) { Icon(StudioIcons.Close, contentDescription = null, modifier = Modifier.size(16.dp), tint = colors.muted) }
        } else {
            Spacer(Modifier.width(8.dp))
        }
    }
}

// ---------- Drawer ----------

/**
 * The page shrinks back and dims while the drawer slides over it. It opens from a button or by
 * dragging the page to the right, and follows the finger, the back gesture included.
 */
@Composable
fun StudioDrawerHost(
    open: Boolean,
    onOpenChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    gesturesEnabled: Boolean = true,
    drawer: @Composable () -> Unit,
    content: @Composable () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.motion
    val scope = rememberCoroutineScope()
    // Kept between closed and open: a quick flick to the left on a closed drawer would carry it
    // below zero, and a corner size below zero crashes the app.
    val progress = remember { Animatable(if (open) 1f else 0f).apply { updateBounds(0f, 1f) } }
    val shown by remember { derivedStateOf { progress.value > 0f } }
    val currentOpen by rememberUpdatedState(open)
    LaunchedEffect(open, motion) { progress.animateTo(if (open) 1f else 0f, motion.page(0.0005f)) }
    PredictiveBackHandler(enabled = open) { events ->
        try {
            events.collect { progress.snapTo(1f - 0.22f * it.progress) }
            onOpenChange(false)
        } catch (stopped: CancellationException) {
            scope.launch { progress.animateTo(1f, motion.page(0.0005f)) }
            throw stopped
        }
    }

    BoxWithConstraints(modifier.fillMaxSize().drawBehind { if (progress.value > 0f) drawRect(colors.backstage) }) {
        val width = (maxWidth * 0.878f).coerceAtMost(380.dp)
        val widthPx = with(LocalDensity.current) { width.toPx() }
        val drag = rememberDraggableState { delta ->
            scope.launch { progress.snapTo((progress.value + delta / widthPx).coerceIn(0f, 1f)) }
        }
        val settle: (Float) -> Unit = { velocity ->
            val next = when {
                velocity > 700f -> true
                velocity < -700f -> false
                else -> progress.value > 0.5f
            }
            // Carries on at the speed of the finger.
            scope.launch { progress.animateTo(if (next) 1f else 0f, motion.page(0.0005f), initialVelocity = velocity / widthPx) }
            if (next != currentOpen) onOpenChange(next)
        }
        val dragging = Modifier.draggable(
            state = drag,
            orientation = Orientation.Horizontal,
            enabled = gesturesEnabled || open,
            onDragStopped = { velocity -> settle(velocity) },
        )
        Box(
            Modifier
                .fillMaxSize()
                .then(dragging)
                .graphicsLayer {
                    val p = progress.value
                    val scale = 1f - 0.094f * p
                    scaleX = scale
                    scaleY = scale
                    translationX = 4.6.dp.toPx() * p
                    shape = RoundedCornerShape(28.dp * p)
                    clip = p > 0f
                }
                .drawWithContent {
                    drawContent()
                    if (progress.value > 0f) drawRect(Color.Black.copy(alpha = 0.2f * progress.value))
                },
        ) { content() }
        if (shown) {
            Box(
                Modifier.fillMaxSize().then(dragging).clickable(
                    interactionSource = remember { MutableInteractionSource() }, indication = null, onClickLabel = "关闭菜单",
                ) { onOpenChange(false) },
            )
            Box(
                Modifier
                    .width(width)
                    .fillMaxHeight()
                    .graphicsLayer { translationX = (progress.value - 1f) * widthPx }
                    .background(colors.drawer, RoundedCornerShape(topEnd = 16.dp, bottomEnd = 16.dp))
                    .then(dragging)
                    .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {},
            ) { drawer() }
        }
    }
}

// ---------- Pages over the shell ----------

/**
 * A page that slides in from the right over everything else, while what is under it moves a
 * little to the left and dims. The back gesture pulls it away from the edge, smaller and rounder
 * the further it goes, and letting go carries on from there.
 */
@Composable
fun <T : Any> StudioPushHost(
    page: T?,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
    under: @Composable () -> Unit,
    content: @Composable (T) -> Unit,
) {
    val motion = DreaminaTheme.motion
    val dim = if (DreaminaTheme.colors.isDark) 0.45f else 0.16f
    val at = remember { Animatable(if (page != null) 1f else 0f).apply { updateBounds(0f, 1f) } }
    val pull = remember { Animatable(0f).apply { updateBounds(0f, 1f) } }
    var fromRight by remember { mutableStateOf(false) }
    var last by remember { mutableStateOf(page) }
    if (page != null) last = page
    val shown by remember { derivedStateOf { at.value > 0f } }
    // Nothing of what is under the page can be seen once the page is in place.
    val underInView = remember { derivedStateOf { at.value < 1f || pull.value > 0f } }
    val scope = rememberCoroutineScope()
    LaunchedEffect(page != null, motion) {
        if (page != null) {
            launch { pull.animateTo(0f, motion.page(0.0005f)) }
            at.animateTo(1f, motion.page(0.0005f))
        } else {
            at.animateTo(0f, motion.page(0.0005f))
            pull.snapTo(0f)
        }
    }
    Box(modifier.fillMaxSize()) {
        Box(
            Modifier.fillMaxSize()
                .graphicsLayer {
                    val covered = at.value * (1f - 0.35f * pull.value)
                    translationX = -0.16f * size.width * covered
                    alpha = if (underInView.value) 1f else 0f
                }
                .drawWithContent {
                    drawContent()
                    val covered = at.value * (1f - 0.35f * pull.value)
                    if (covered > 0f) drawRect(Color.Black.copy(alpha = dim * covered))
                },
        ) { CompositionLocalProvider(LocalStudioInView provides underInView) { under() } }
        if (page != null || shown) {
            PredictiveBackHandler(enabled = page != null) { events ->
                try {
                    events.collect {
                        fromRight = it.swipeEdge == BackEventCompat.EDGE_RIGHT
                        if (motion.on) pull.snapTo(it.progress)
                    }
                    onBack()
                } catch (stopped: CancellationException) {
                    scope.launch { pull.animateTo(0f, motion.page(0.0005f)) }
                    throw stopped
                }
            }
            Box(
                Modifier.fillMaxSize()
                    .graphicsLayer {
                        val away = 1f - at.value
                        val p = pull.value
                        val scale = 1f - 0.08f * p
                        scaleX = scale
                        scaleY = scale
                        translationX = away * size.width + (if (fromRight && away == 0f) -1 else 1) * 0.045f * size.width * p
                        shape = RoundedCornerShape(28.dp * maxOf(p, (away * 8f).coerceAtMost(1f)))
                        clip = p > 0f || away > 0f
                    }
                    // Nothing under the page takes its taps.
                    .pointerInput(Unit) {},
            ) { last?.let { content(it) } }
        }
    }
}

// ---------- Refreshing ----------

/** Whether the refresh circle shows: only for a refresh someone asked for, not for the app's own updates. */
@Stable
class StudioRefresh internal constructor(private val start: () -> Unit) {
    var shown by mutableStateOf(false)
        internal set

    fun ask() {
        shown = true
        start()
    }
}

@Composable
fun rememberStudioRefresh(refreshing: Boolean, onRefresh: () -> Unit): StudioRefresh {
    val start by rememberUpdatedState(onRefresh)
    val refresh = remember { StudioRefresh { start() } }
    LaunchedEffect(refresh.shown, refreshing) {
        // A quick answer still leaves the circle up long enough to be seen.
        if (refresh.shown && !refreshing) {
            delay(400)
            refresh.shown = false
        }
    }
    return refresh
}

// ---------- Small parts ----------

/** A picker on a light track: the chosen step is a black capsule. */
@Composable
fun <T> StudioStepSlider(
    options: List<T>,
    selected: T,
    label: (T) -> String,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    if (options.isEmpty()) return
    val index = options.indexOf(selected).coerceAtLeast(0)
    var dragX by remember { mutableFloatStateOf(0f) }
    BoxWithConstraints(modifier.fillMaxWidth().height(44.dp).background(colors.card, CircleShape)) {
        val step = maxWidth / options.size
        val stepPx = with(LocalDensity.current) { step.toPx() }
        val pillWidth = maxOf(step, 58.dp)
        val room = maxWidth - pillWidth
        val x by animateDpAsState(
            if (options.size > 1) room * (index / (options.size - 1f)) else 0.dp,
            DreaminaTheme.motion.slide(), label = "stepPill",
        )
        Row(
            Modifier.fillMaxSize().draggable(
                orientation = Orientation.Horizontal,
                state = rememberDraggableState { delta ->
                    dragX += delta
                    val next = (dragX / stepPx).toInt().coerceIn(0, options.lastIndex)
                    if (options[next] != selected) onSelect(options[next])
                },
                onDragStarted = { dragX = it.x },
            ),
        ) {
            options.forEach { option ->
                Box(
                    Modifier.weight(1f).fillMaxHeight().clickable(
                        interactionSource = remember { MutableInteractionSource() }, indication = null,
                    ) { onSelect(option) }.semantics { contentDescription = label(option) },
                    contentAlignment = Alignment.Center,
                ) {
                    Box(Modifier.size(4.dp).background(colors.lineHover, CircleShape))
                }
            }
        }
        Box(
            Modifier.padding(4.dp).graphicsLayer { translationX = x.toPx() }.size(pillWidth - 8.dp, 36.dp).background(colors.ink, CircleShape),
            contentAlignment = Alignment.Center,
        ) {
            Text(label(options[index]), style = MaterialTheme.typography.labelLarge, color = colors.onInk, maxLines = 1, softWrap = false)
        }
    }
}

/** Rounded picture-free placeholder for a person: the first letter on a quiet circle. */
@Composable
fun StudioInitial(name: String, size: Dp, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Box(modifier.size(size).background(colors.brandSoft, CircleShape), contentAlignment = Alignment.Center) {
        Text(
            name.trim().take(1).ifBlank { "我" }.uppercase(),
            style = MaterialTheme.typography.titleMedium.copy(fontSize = (size.value * 0.42f).roundToInt().sp, lineHeight = (size.value * 0.5f).roundToInt().sp),
            color = colors.brandInk, textAlign = TextAlign.Center,
        )
    }
}

/** A round tick, drawn only: the row around it takes the tap. */
@Composable
fun StudioCheck(checked: Boolean, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Box(
        modifier.size(20.dp).then(
            if (checked) Modifier.background(colors.ink, CircleShape) else Modifier.studioOutline(colors.faint, 10.dp, 1.5.dp),
        ),
        contentAlignment = Alignment.Center,
    ) {
        if (checked) Icon(StudioIcons.Check, contentDescription = null, modifier = Modifier.size(13.dp), tint = colors.onInk)
    }
}

// ---------- Inline note ----------

/** One quiet line of feedback. Only a problem gets a colour. */
@Composable
fun StudioNote(
    text: String,
    modifier: Modifier = Modifier,
    tone: BadgeTone = BadgeTone.Neutral,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
    onClose: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val ink = when (tone) {
        BadgeTone.Danger -> colors.dangerInk
        BadgeTone.Warm -> colors.warmInk
        else -> colors.muted
    }
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(if (tone == BadgeTone.Danger) colors.dangerSoft else studioFill(), RoundedCornerShape(16.dp))
            .heightIn(min = 44.dp)
            .padding(start = 14.dp, end = if (onClose != null) 4.dp else 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text, modifier = Modifier.weight(1f).padding(vertical = 11.dp),
            style = MaterialTheme.typography.bodySmall, color = ink,
        )
        if (actionLabel != null && onAction != null) {
            Text(
                actionLabel,
                modifier = Modifier.padding(start = 6.dp).clip(CircleShape).clickable(onClick = onAction).padding(horizontal = 10.dp, vertical = 8.dp),
                style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium), color = colors.ink,
            )
        }
        if (onClose != null) {
            Box(
                Modifier.size(36.dp).clip(CircleShape).clickable(onClick = onClose).semantics { contentDescription = "关闭提示" },
                contentAlignment = Alignment.Center,
            ) { Icon(StudioIcons.Close, contentDescription = null, modifier = Modifier.size(16.dp), tint = ink) }
        }
    }
}
