package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.add
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.util.lerp

/** Distances shared by every page. All of them were measured on a phone, in dp. */
object StudioMetrics {
    val PageMargin = 16.dp
    val TopBarAbove = 12.dp
    val TopBarBelow = 10.5.dp
    val RoundButton = 44.dp
    val RoundIcon = 20.dp
    val PanelCorner = 28.dp
    val BigTitleHeight = 60.dp
    val ListInset = 26.dp
    val ListTextStart = 65.dp
    val ListRow = 48.dp
    val CardMargin = 12.dp
    val CardRow = 56.dp
    val CardGap = 2.2.dp
    val CardCorner = 16.dp
    val CardInnerCorner = 2.dp
    val GroupGap = 24.dp
    /** Space between the wide floating button and the tab bar. */
    val FabAbove = 31.dp
    val TabPillHeight = 48.dp
    /** The two main tabs in the middle, and the quieter ones beside them. */
    val MainTabWidth = 92.dp
    val SideTabWidth = 65.dp
}

val StudioPanelShape: Shape = RoundedCornerShape(topStart = StudioMetrics.PanelCorner, topEnd = StudioMetrics.PanelCorner)

/**
 * The frame of every full page: round buttons on a grey page and the content on a panel whose
 * top corners are rounded. A page with [bigTitle] shows it on the grey, above the panel.
 */
@Composable
fun StudioPage(
    modifier: Modifier = Modifier,
    bigTitle: String? = null,
    panel: Boolean = true,
    leading: (@Composable () -> Unit)? = null,
    center: (@Composable BoxScope.() -> Unit)? = null,
    trailing: (@Composable RowScope.() -> Unit)? = null,
    content: @Composable BoxScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val fade = LocalStudioPageFade.current
    val inside = fade?.inside ?: Modifier
    Column(
        modifier = modifier
            .fillMaxSize()
            .then(fade?.frame ?: Modifier)
            .background(if (colors.overWallpaper) Color.Transparent else colors.bg)
            .statusBarsPadding(),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(
                    start = StudioMetrics.PageMargin,
                    end = StudioMetrics.PageMargin,
                    top = StudioMetrics.TopBarAbove,
                )
                .height(StudioMetrics.RoundButton),
        ) {
            if (leading != null) Box(Modifier.align(Alignment.CenterStart)) { leading() }
            if (center != null) Box(Modifier.matchParentSize().then(inside)) { center() }
            if (trailing != null) {
                Row(
                    modifier = Modifier.align(Alignment.CenterEnd).then(inside),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    content = trailing,
                )
            }
        }
        val motion = DreaminaTheme.motion
        // The title row closes when a page drops its title, for example while searching.
        val titleRoom by animateDpAsState(
            if (bigTitle != null) StudioMetrics.BigTitleHeight else StudioMetrics.TopBarBelow, motion.morph(), label = "titleRoom",
        )
        Box(
            modifier = inside.fillMaxWidth().layout { measurable, constraints ->
                val height = titleRoom.roundToPx()
                val placeable = measurable.measure(constraints.copy(minHeight = 0, maxHeight = StudioMetrics.BigTitleHeight.roundToPx()))
                layout(constraints.maxWidth, height) { placeable.place(0, height - placeable.height) }
            },
        ) {
            AnimatedContent(
                targetState = bigTitle,
                transitionSpec = { motion.through() },
                label = "title",
            ) { title ->
                Box(
                    modifier = Modifier.fillMaxWidth().height(StudioMetrics.BigTitleHeight).padding(start = 17.dp, end = 17.dp),
                    contentAlignment = Alignment.CenterStart,
                ) {
                    if (title != null) {
                        Text(
                            text = title,
                            modifier = Modifier.semantics { heading() },
                            style = MaterialTheme.typography.headlineLarge,
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
        if (panel) {
            Box(
                modifier = Modifier.fillMaxSize().clip(StudioPanelShape).background(colors.surface).then(inside),
                content = content,
            )
        } else {
            Box(modifier = Modifier.fillMaxSize().then(inside), content = content)
        }
    }
}

/** A page title in the middle of the top bar, or next to the first button when [start] is true. */
@Composable
fun BoxScope.StudioBarTitle(text: String, modifier: Modifier = Modifier, start: Boolean = false, onClick: (() -> Unit)? = null) {
    StudioSwap(
        text, modifier
            .align(if (start) Alignment.CenterStart else Alignment.Center)
            .padding(start = if (start) 56.dp else 100.dp, end = 100.dp)
            .then(if (onClick != null) Modifier.clip(CircleShape).quietClick(onClick).padding(horizontal = 4.dp, vertical = 8.dp) else Modifier),
        contentAlignment = if (start) Alignment.CenterStart else Alignment.Center,
    ) {
        Text(
            text = it, style = MaterialTheme.typography.titleMedium, color = DreaminaTheme.colors.ink,
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

/** The 44dp round button used in page bars and the drawer. */
@Composable
fun StudioRoundButton(
    icon: ImageVector,
    description: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    dot: Boolean = false,
    container: Color = DreaminaTheme.colors.control,
    tint: Color = DreaminaTheme.colors.ink,
    outlined: Boolean = false,
    size: Dp = StudioMetrics.RoundButton,
    iconSize: Dp = StudioMetrics.RoundIcon,
) {
    val colors = DreaminaTheme.colors
    StudioTap(
        onClick = onClick,
        modifier = modifier.size(size).semantics { contentDescription = description },
        enabled = enabled,
        shape = CircleShape,
        color = container,
        contentColor = if (enabled) tint else colors.faint,
        border = if (outlined) BorderStroke(1.2.dp, colors.line) else null,
        give = 0.9f,
    ) {
        Box(contentAlignment = Alignment.Center) {
            StudioSwapIcon(icon, iconSize, LocalContentColor.current)
            StudioBarDot(dot)
        }
    }
}

/** A bare icon that takes taps, such as the eye in a password field. */
@Composable
fun StudioIconButton(
    icon: ImageVector,
    description: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    tint: Color = DreaminaTheme.colors.muted,
    iconSize: Dp = 20.dp,
) = StudioRoundButton(icon, description, onClick, modifier, enabled, container = Color.Transparent, tint = tint, iconSize = iconSize)

@Composable
fun StudioDot(modifier: Modifier = Modifier, color: Color = DreaminaTheme.colors.brand) {
    Box(modifier.size(7.dp).background(color, CircleShape))
}

/** The unread mark on a round button; it pops in and out. */
@Composable
private fun BoxScope.StudioBarDot(visible: Boolean) {
    val motion = DreaminaTheme.motion
    AnimatedVisibility(
        visible = visible, enter = motion.pop, exit = motion.unpop,
        modifier = Modifier.align(Alignment.TopEnd).padding(top = 11.dp, end = 11.dp),
    ) { StudioDot() }
}

class StudioBarAction(
    val icon: ImageVector,
    val description: String,
    val dot: Boolean = false,
    val enabled: Boolean = true,
    val onClick: () -> Unit,
)

/** Two or more actions that share one capsule, split by thin gaps. */
@Composable
fun StudioSplitActions(actions: List<StudioBarAction>, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    if (actions.size == 1) {
        val only = actions.first()
        StudioRoundButton(only.icon, only.description, only.onClick, modifier, enabled = only.enabled, dot = only.dot)
        return
    }
    Row(modifier = modifier, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        actions.forEachIndexed { index, action ->
            val outer = 22.dp
            val inner = 8.dp
            val first = index == 0
            val last = index == actions.lastIndex
            val shape = RoundedCornerShape(
                topStart = if (first) outer else inner, bottomStart = if (first) outer else inner,
                topEnd = if (last) outer else inner, bottomEnd = if (last) outer else inner,
            )
            StudioTap(
                onClick = action.onClick,
                modifier = Modifier.size(width = 45.dp, height = 44.dp).semantics { contentDescription = action.description },
                enabled = action.enabled,
                shape = shape,
                color = colors.control,
                contentColor = if (action.enabled) colors.ink else colors.faint,
                give = 0.92f,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    StudioSwapIcon(action.icon, StudioMetrics.RoundIcon, LocalContentColor.current)
                    StudioBarDot(action.dot)
                }
            }
        }
    }
}

/** The wide black button that floats over a list page. */
@Composable
fun StudioFab(text: String, icon: ImageVector, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    StudioTap(
        onClick = onClick,
        modifier = modifier.height(44.dp),
        shape = CircleShape,
        color = colors.ink,
        contentColor = colors.onInk,
        shadowElevation = 3.dp,
    ) {
        Row(
            modifier = Modifier.padding(start = 15.dp, end = 18.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.onInk)
            Text(text, style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold), color = colors.onInk, maxLines = 1)
        }
    }
}

/** A small grey heading above a list, with an optional count or action on the right. */
@Composable
fun StudioSectionTitle(
    text: String,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier = modifier.fillMaxWidth().heightIn(min = 40.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = text,
            modifier = Modifier.weight(1f).semantics { heading() },
            style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal),
            color = DreaminaTheme.colors.muted,
        )
        trailing?.invoke()
    }
}

/** One plain row of a list page: thin icon, name, and a quiet note on the right. */
@Composable
fun StudioListRow(
    title: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    note: String? = null,
    selected: Boolean = false,
    inset: Dp = StudioMetrics.ListInset,
    onLongClick: (() -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = StudioMetrics.ListRow)
            .quietClick(onClick, onLongClick)
            .padding(start = inset, end = inset),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp), tint = colors.muted)
            Spacer(Modifier.width(19.dp))
        }
        Text(
            text = title,
            modifier = Modifier.weight(1f),
            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal),
            color = colors.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (!note.isNullOrBlank()) {
            Spacer(Modifier.width(12.dp))
            Text(note, style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1)
        }
        trailing?.invoke()
    }
}

// ---------- Cards made of rows ----------

class StudioGroupScope internal constructor() {
    internal val rows = mutableListOf<@Composable (Shape) -> Unit>()

    /** Any content; it gets the card background and the right corners. */
    fun item(content: @Composable () -> Unit) {
        rows += { shape ->
            Surface(modifier = Modifier.fillMaxWidth(), shape = shape, color = cardFill()) { content() }
        }
    }

    fun row(
        title: String,
        subtitle: String? = null,
        value: String? = null,
        icon: ImageVector? = null,
        selected: Boolean = false,
        danger: Boolean = false,
        enabled: Boolean = true,
        chevron: Boolean? = null,
        badge: String? = null,
        subtitleLines: Int = 2,
        leading: (@Composable () -> Unit)? = null,
        trailing: (@Composable () -> Unit)? = null,
        onClick: (() -> Unit)? = null,
    ) {
        rows += { shape ->
            StudioCardRow(
                title, shape, Modifier, subtitle, value, icon, selected, danger, enabled,
                chevron ?: (onClick != null && trailing == null && !selected && !danger && value != null),
                badge, subtitleLines, leading, trailing, onClick,
            )
        }
    }
}

/** A row with a switch; the whole row takes the tap. */
fun StudioGroupScope.switchRow(
    title: String,
    checked: Boolean,
    subtitle: String? = null,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    onCheckedChange: (Boolean) -> Unit,
) = item {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .toggleable(value = checked, enabled = enabled, role = Role.Switch, onValueChange = onCheckedChange)
            .heightIn(min = StudioMetrics.CardRow)
            .padding(start = if (icon != null) 16.dp else 12.6.dp, end = 13.dp, top = 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.ink)
            Spacer(Modifier.width(13.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge, color = if (enabled) colors.ink else colors.faint)
            if (!subtitle.isNullOrBlank()) Text(subtitle, style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
        Spacer(Modifier.width(12.dp))
        StudioSwitch(checked, enabled = enabled)
    }
}

/** Black when on. Drawn only: the row around it takes the tap. */
@Composable
fun StudioSwitch(checked: Boolean, modifier: Modifier = Modifier, enabled: Boolean = true) {
    val colors = DreaminaTheme.colors
    val at by animateFloatAsState(if (checked) 1f else 0f, DreaminaTheme.motion.slide(0.001f), label = "switch")
    val off = if (colors.isDark) colors.lineHover else Color(0xFFD9D9D9)
    Box(
        modifier.size(width = 46.dp, height = 28.dp).graphicsLayer { alpha = if (enabled) 1f else 0.45f }
            .drawBehind { drawRoundRect(lerp(off, colors.ink, at.coerceIn(0f, 1f)), cornerRadius = CornerRadius(size.height / 2f)) },
        contentAlignment = Alignment.CenterStart,
    ) {
        Box(
            Modifier.padding(start = 3.dp).graphicsLayer { translationX = 18.dp.toPx() * at }.size(22.dp)
                .drawBehind { drawCircle(if (colors.isDark) lerp(colors.muted, colors.onInk, at.coerceIn(0f, 1f)) else colors.onInk) },
        )
    }
}

/** Rows that read as one card: round outside, nearly square where they touch. */
@Composable
fun StudioGroup(modifier: Modifier = Modifier, content: StudioGroupScope.() -> Unit) {
    val scope = StudioGroupScope().apply(content)
    Column(modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(StudioMetrics.CardGap)) {
        scope.rows.forEachIndexed { index, row -> row(studioRowShape(index, scope.rows.size)) }
    }
}

fun studioRowShape(index: Int, count: Int): RoundedCornerShape {
    val top = if (index == 0) StudioMetrics.CardCorner else StudioMetrics.CardInnerCorner
    val bottom = if (index == count - 1) StudioMetrics.CardCorner else StudioMetrics.CardInnerCorner
    return RoundedCornerShape(topStart = top, topEnd = top, bottomStart = bottom, bottomEnd = bottom)
}

@Composable
fun StudioCardRow(
    title: String,
    shape: Shape,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    value: String? = null,
    icon: ImageVector? = null,
    selected: Boolean = false,
    danger: Boolean = false,
    enabled: Boolean = true,
    chevron: Boolean = false,
    badge: String? = null,
    subtitleLines: Int = 2,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    onClick: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    val titleColor = when {
        !enabled -> colors.faint
        danger -> colors.danger
        selected -> colors.brandInk
        else -> colors.ink
    }
    val row: @Composable () -> Unit = {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = if (subtitle.isNullOrBlank()) StudioMetrics.CardRow else 60.6.dp)
                .padding(start = if (icon != null || leading != null) 16.dp else 12.6.dp, end = 15.dp, top = 9.dp, bottom = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (leading != null) {
                leading()
                Spacer(Modifier.width(14.dp))
            } else if (icon != null) {
                Icon(icon, contentDescription = null, modifier = Modifier.size(18.dp), tint = if (danger) colors.danger else colors.ink)
                Spacer(Modifier.width(13.dp))
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = title,
                        modifier = Modifier.weight(1f, fill = false),
                        style = MaterialTheme.typography.bodyLarge.copy(
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal, lineHeight = 22.sp,
                        ),
                        color = titleColor,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (!badge.isNullOrBlank()) {
                        Spacer(Modifier.width(7.dp))
                        StudioTag(badge)
                    }
                }
                if (!subtitle.isNullOrBlank()) {
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (selected) colors.brandInk else colors.muted,
                        maxLines = subtitleLines,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (!value.isNullOrBlank()) {
                Spacer(Modifier.width(12.dp))
                Text(
                    value, style = MaterialTheme.typography.bodyMedium, color = colors.muted, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 180.dp),
                )
            }
            if (trailing != null) {
                Spacer(Modifier.width(12.dp))
                trailing()
            }
            val motion = DreaminaTheme.motion
            AnimatedVisibility(selected, enter = motion.pop, exit = motion.unpop) {
                Icon(
                    StudioIcons.Check, contentDescription = "已选", modifier = Modifier.padding(start = 12.dp).size(22.dp), tint = colors.brandInk,
                )
            }
            if (!selected && chevron) {
                Spacer(Modifier.width(6.dp))
                Icon(StudioIcons.ChevronRight, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted)
            }
        }
    }
    if (onClick != null) {
        StudioTap(onClick, modifier.fillMaxWidth(), enabled, shape, color = cardFill(), give = 1f, content = row)
    } else {
        Surface(modifier = modifier.fillMaxWidth(), shape = shape, color = cardFill(), content = row)
    }
}

/** Cards are white on a grey page or sheet, and light grey where the caller sets a fill on a white panel. */
@Composable
private fun cardFill(): Color {
    val fill = LocalStudioFill.current
    return if (fill == Color.Unspecified) DreaminaTheme.colors.card else fill
}

/** The small grey label next to a row title. */
@Composable
fun StudioTag(text: String, modifier: Modifier = Modifier, strong: Boolean = false) {
    val colors = DreaminaTheme.colors
    Text(
        text = text,
        modifier = modifier
            .background(if (strong) colors.brandSoft else colors.surfaceSubtle, CircleShape)
            .padding(horizontal = 7.dp, vertical = 2.dp),
        style = MaterialTheme.typography.labelSmall,
        color = if (strong) colors.brandInk else colors.muted,
        maxLines = 1,
    )
}

// ---------- Tab bar ----------

class StudioTab(
    val label: String,
    val icon: ImageVector,
    val selectedIcon: ImageVector,
    val dot: Boolean = false,
    val badge: Int = 0,
    /** One of the main places: larger, on a shared tray, and black when open. */
    val main: Boolean = false,
)

/**
 * The main tabs sit together in the middle, the others stay quiet at the sides. Tap to switch, or press and slide: a black label follows the finger and
 * lifting it opens that tab. [onPreview] reports the tab under the finger, null when let go.
 */
@Composable
fun StudioTabBar(
    tabs: List<StudioTab>,
    selected: Int,
    onSelect: (Int) -> Unit,
    modifier: Modifier = Modifier,
    onPreview: (Int?) -> Unit = {},
) {
    val colors = DreaminaTheme.colors
    val haptic = LocalHapticFeedback.current
    val motion = DreaminaTheme.motion
    val currentSelect by rememberUpdatedState(onSelect)
    val currentPreview by rememberUpdatedState(onPreview)
    var sliding by remember { mutableStateOf<Int?>(null) }
    var width by remember { mutableIntStateOf(0) }
    val shown = sliding ?: selected
    val pill by animateFloatAsState(shown.toFloat(), motion.slide(0.001f), label = "tabPill")

    val widths = tabs.map { if (it.main) StudioMetrics.MainTabWidth else StudioMetrics.SideTabWidth }
    val starts = widths.runningFold(0.dp) { sum, next -> sum + next }
    val fullWidth = starts.last()
    val onMain by animateFloatAsState(if (tabs[shown].main) 1f else 0f, motion.slide(0.001f), label = "tabPillTone")

    /** Where the pill is between two tabs, as a value that runs along the bar. */
    fun along(values: List<Dp>): Dp {
        val at = pill.coerceIn(0f, tabs.lastIndex.toFloat())
        val left = at.toInt()
        val right = (left + 1).coerceAtMost(tabs.lastIndex)
        return lerp(values[left].value, values[right].value, at - left).dp
    }

    fun tabAt(x: Float): Int {
        val at = fullWidth * (x / width.coerceAtLeast(1))
        return (starts.indexOfLast { it <= at }).coerceIn(0, tabs.lastIndex)
    }

    Box(modifier = modifier.fillMaxWidth(), contentAlignment = Alignment.BottomCenter) {
        Box(
            modifier = Modifier
                .width(fullWidth)
                .height(StudioMetrics.TabPillHeight)
                .onSizeChanged { width = it.width }
                .pointerInput(widths) {
                    detectDragGesturesAfterLongPress(
                        onDragStart = { at ->
                            sliding = tabAt(at.x).also(currentPreview)
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                        },
                        onDragEnd = {
                            sliding?.let(currentSelect)
                            sliding = null
                            currentPreview(null)
                        },
                        onDragCancel = {
                            sliding = null
                            currentPreview(null)
                        },
                        onDrag = { change, _ ->
                            change.consume()
                            val next = tabAt(change.position.x)
                            if (next != sliding) {
                                sliding = next
                                currentPreview(next)
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            }
                        },
                    )
                }
                .selectableGroup()
                .drawBehind {
                    val round = CornerRadius(size.height / 2)
                    val first = tabs.indexOfFirst { it.main }
                    if (first >= 0) {
                        val last = tabs.indexOfLast { it.main }
                        drawRoundRect(
                            colors.dockIndicator, Offset(starts[first].toPx(), 0f),
                            Size((starts[last + 1] - starts[first]).toPx(), size.height), round,
                        )
                    }
                    drawRoundRect(
                        colors.ink.copy(alpha = onMain.coerceIn(0f, 1f)),
                        Offset(along(starts).toPx(), 0f), Size(along(widths).toPx(), size.height), round,
                    )
                },
        ) {
            Row {
                tabs.forEachIndexed { index, tab ->
                    val isSelected = index == shown
                    val tint by animateColorAsState(
                        when {
                            tab.main -> if (isSelected) colors.onInk else colors.ink
                            else -> if (isSelected) colors.ink else colors.faint
                        },
                        motion.tint(), label = "tabTint",
                    )
                    val iconSize = if (tab.main) 24.dp else 20.dp
                    val filled by animateFloatAsState(if (isSelected) 1f else 0f, motion.slide(0.001f), label = "tabIcon")
                    val interactions = remember { MutableInteractionSource() }
                    Column(
                        modifier = Modifier
                            .size(widths[index], StudioMetrics.TabPillHeight)
                            .selectable(
                                selected = index == selected,
                                interactionSource = interactions,
                                indication = null,
                                role = Role.Tab,
                                onClick = {
                                    if (index != selected) haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    currentSelect(index)
                                },
                            )
                            .studioGive(interactions, 0.9f, motion.on),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Spacer(Modifier.height(if (tab.main) 4.dp else 6.5.dp))
                        Box {
                            Icon(
                                tab.icon, contentDescription = null, tint = tint,
                                modifier = Modifier.size(iconSize).graphicsLayer { alpha = (1f - filled).coerceIn(0f, 1f) },
                            )
                            Icon(
                                tab.selectedIcon, contentDescription = null, tint = tint,
                                modifier = Modifier.size(iconSize).graphicsLayer {
                                    alpha = filled.coerceIn(0f, 1f)
                                    scaleX = 0.7f + 0.3f * filled
                                    scaleY = scaleX
                                },
                            )
                            var count by remember { mutableIntStateOf(tab.badge) }
                            if (tab.badge > 0) count = tab.badge
                            androidx.compose.animation.AnimatedVisibility(
                                tab.badge > 0, Modifier.align(Alignment.TopEnd).offset(x = 10.dp, y = (-3).dp), motion.pop, motion.unpop,
                            ) {
                                Text(
                                    text = if (count > 99) "99+" else count.toString(),
                                    modifier = Modifier
                                        .background(colors.brand, CircleShape)
                                        .widthIn(min = 15.dp)
                                        .padding(horizontal = 4.dp),
                                    style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.sp, lineHeight = 15.sp, fontWeight = FontWeight.Medium),
                                    color = colors.onBrand,
                                    textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                                    maxLines = 1,
                                )
                            }
                            androidx.compose.animation.AnimatedVisibility(
                                tab.dot && tab.badge == 0, Modifier.align(Alignment.TopEnd).offset(x = 4.dp, y = (-1).dp), motion.pop, motion.unpop,
                            ) { StudioDot() }
                        }
                        Spacer(Modifier.height(2.dp))
                        Text(
                            text = tab.label,
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = if (tab.main) 11.sp else 10.sp, lineHeight = 13.sp,
                                fontWeight = if (isSelected || tab.main) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = tint,
                            maxLines = 1,
                        )
                    }
                }
            }
            AnimatedVisibility(
                visible = sliding != null,
                modifier = Modifier.graphicsLayer { translationX = along(starts).toPx() }.offset(y = (-46).dp),
                enter = motion.pop,
                exit = motion.unpop,
            ) {
                Box(Modifier.width(widths[shown]), contentAlignment = Alignment.Center) {
                    Text(
                        text = tabs[shown].label,
                        modifier = Modifier.background(colors.ink, CircleShape).padding(horizontal = 14.dp, vertical = 6.dp),
                        style = MaterialTheme.typography.labelLarge,
                        color = colors.onInk,
                        maxLines = 1,
                        softWrap = false,
                    )
                }
            }
        }
    }
}

/** Space that the tab bar takes at the bottom of a page, without the system bar. */
val StudioTabBarHeight = 69.dp

/** How far up from the system bar nothing of a page shows while the tab bar floats over it. */
private val TabBarClear = 62.dp

/**
 * Fades scrolled content out towards the bottom edge: nothing is left in the last [clear], and the
 * [fade] above it goes from full to nothing. Works over any background, a wallpaper included.
 */
fun Modifier.studioFadeOut(clear: Dp, fade: Dp = 24.dp): Modifier = this
    .graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }
    .drawWithContent {
        drawContent()
        val end = size.height - clear.toPx()
        drawRect(
            brush = Brush.verticalGradient(listOf(Color.Black, Color.Transparent), startY = end - fade.toPx(), endY = end),
            blendMode = BlendMode.DstIn,
        )
    }

/** [studioFadeOut] for a list that scrolls behind the tab bar. */
@Composable
fun Modifier.studioFadeBehindTabBar(): Modifier =
    studioFadeOut(clear = TabBarClear + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding())

/**
 * The bottom room of a page with an input box: above the tab bar at rest, just above the keyboard
 * while it is up. The larger of the two wins on every frame, so the box rides up with the
 * keyboard the moment the keyboard reaches it.
 */
@Composable
fun Modifier.studioAboveTabBar(): Modifier = windowInsetsPadding(
    WindowInsets.ime.add(WindowInsets(bottom = 16.dp))
        .union(WindowInsets.navigationBars.add(WindowInsets(bottom = StudioTabBarHeight)))
        .only(WindowInsetsSides.Bottom),
)

/**
 * The tab bar over the bottom of whichever page is open. It belongs to the shell, so it stays put
 * while pages change, and it fades as the keyboard comes up over it. What is behind it takes no taps.
 */
@Composable
fun BoxScope.StudioFloatingTabBar(modifier: Modifier = Modifier, bar: @Composable () -> Unit) {
    val ime = WindowInsets.ime
    val system = WindowInsets.navigationBars
    Box(
        modifier = modifier.align(Alignment.BottomCenter).fillMaxWidth()
            .graphicsLayer {
                val room = system.getBottom(this) + StudioTabBarHeight.toPx()
                alpha = (1f - 1.6f * ime.getBottom(this) / room).coerceIn(0f, 1f)
            }
            .navigationBarsPadding(),
        contentAlignment = Alignment.BottomCenter,
    ) {
        Box(Modifier.fillMaxWidth().height(TabBarClear).pointerInput(Unit) { detectTapGestures { } })
        Box(Modifier.padding(bottom = 5.dp)) { bar() }
    }
}

/** Content column with the standard card margin, for pages without a panel. */
@Composable
fun StudioCards(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier = modifier.fillMaxWidth().padding(horizontal = StudioMetrics.CardMargin),
        verticalArrangement = Arrangement.spacedBy(StudioMetrics.GroupGap),
        content = content,
    )
}

// ---------- What the shell lends to each tab ----------

/** What a page needs from the shell around it. */
class StudioShell(
    val openDrawer: () -> Unit = {},
    val menuDot: Boolean = false,
)

val LocalStudioShell = staticCompositionLocalOf { StudioShell() }

/** The first button of a page: the menu, or the way [back] when there is one. The icon turns from one into the other. */
@Composable
fun StudioNavButton(back: (() -> Unit)?, modifier: Modifier = Modifier) {
    val shell = LocalStudioShell.current
    StudioRoundButton(
        if (back != null) StudioIcons.ArrowBack else StudioIcons.Menu, if (back != null) "返回" else "打开菜单",
        back ?: shell.openDrawer, modifier, dot = back == null && shell.menuDot,
    )
}

@Composable
fun StudioMenuButton(modifier: Modifier = Modifier) = StudioNavButton(null, modifier)

@Composable
fun StudioBackButton(onBack: () -> Unit, modifier: Modifier = Modifier) {
    StudioRoundButton(StudioIcons.ArrowBack, "返回", onBack, modifier)
}
