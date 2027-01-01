package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.VisibilityThreshold
import androidx.compose.animation.expandHorizontally
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkHorizontally
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.SheetState
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun DreaminaCard(
    modifier: Modifier = Modifier,
    containerColor: Color = Color.Unspecified,
    borderColor: Color = Color.Unspecified,
    contentPadding: PaddingValues = PaddingValues(16.dp),
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val fill = if (containerColor == Color.Unspecified) studioFill() else containerColor
    val shape = RoundedCornerShape(StudioMetrics.CardCorner)
    val border = if (borderColor == Color.Unspecified) null else BorderStroke(1.dp, borderColor)
    val body: @Composable () -> Unit = { Column(modifier = Modifier.padding(contentPadding), content = content) }
    if (onClick != null) {
        StudioTap(onClick = onClick, modifier = modifier, shape = shape, color = fill, border = border, give = 0.98f, content = body)
    } else {
        Surface(modifier = modifier, shape = shape, color = fill, border = border, content = body)
    }
}

@Composable
fun DreaminaPrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    loading: Boolean = false,
    leadingIcon: (@Composable () -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    StudioTap(
        onClick = onClick,
        modifier = modifier.heightIn(min = 48.dp),
        enabled = enabled && !loading,
        shape = CircleShape,
        color = if (enabled || loading) colors.ink else colors.lineHover,
        contentColor = if (enabled || loading || !colors.isDark) colors.onInk else colors.faint,
    ) { ButtonBody(text, loading, leadingIcon, PaddingValues(horizontal = 20.dp, vertical = 12.dp)) }
}

@Composable
fun DreaminaSecondaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    loading: Boolean = false,
    containerColor: Color = Color.Unspecified,
    contentColor: Color = DreaminaTheme.colors.ink,
    borderColor: Color = Color.Unspecified,
    leadingIcon: (@Composable () -> Unit)? = null,
) {
    val fill = if (containerColor == Color.Unspecified) studioFill() else containerColor
    StudioTap(
        onClick = onClick,
        modifier = modifier.heightIn(min = 48.dp),
        enabled = enabled && !loading,
        shape = CircleShape,
        color = fill,
        contentColor = if (enabled || loading) contentColor else DreaminaTheme.colors.faint,
        border = if (borderColor == Color.Unspecified) null else BorderStroke(1.dp, borderColor),
    ) { ButtonBody(text, loading, leadingIcon, PaddingValues(horizontal = 18.dp, vertical = 12.dp)) }
}

/** The spinner slides in beside the label, so a button never jumps when it starts working. */
@Composable
private fun ButtonBody(text: String, loading: Boolean, leadingIcon: (@Composable () -> Unit)?, padding: PaddingValues) {
    val motion = DreaminaTheme.motion
    Row(
        modifier = Modifier.padding(padding),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        AnimatedVisibility(
            visible = loading || leadingIcon != null,
            enter = if (motion.on) fadeIn(motion.appear()) + expandHorizontally(motion.morph(IntSize.VisibilityThreshold)) else EnterTransition.None,
            exit = if (motion.on) fadeOut(motion.vanish()) + shrinkHorizontally(motion.morph(IntSize.VisibilityThreshold)) else ExitTransition.None,
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (loading || leadingIcon == null) {
                    CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 1.8.dp, color = LocalContentColor.current)
                } else {
                    leadingIcon()
                }
                Spacer(Modifier.width(8.dp))
            }
        }
        StudioMorph(text) { Text(text = it, style = MaterialTheme.typography.labelLarge, maxLines = 1) }
    }
}

@Composable
fun DreaminaTextField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    modifier: Modifier = Modifier,
    placeholder: String = "",
    enabled: Boolean = true,
    isError: Boolean = false,
    supportingText: String? = null,
    singleLine: Boolean = true,
    leadingIcon: (@Composable () -> Unit)? = null,
    trailingIcon: (@Composable () -> Unit)? = null,
    visualTransformation: VisualTransformation = VisualTransformation.None,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    keyboardActions: KeyboardActions = KeyboardActions.Default,
) {
    val colors = DreaminaTheme.colors
    val fill = studioFill()
    Column(modifier = modifier) {
        TextField(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier.fillMaxWidth(),
            enabled = enabled,
            singleLine = singleLine,
            isError = isError,
            textStyle = MaterialTheme.typography.bodyLarge,
            label = if (label.isNotEmpty()) {
                { Text(text = label) }
            } else {
                null
            },
            placeholder = if (placeholder.isNotEmpty()) {
                { Text(text = placeholder, style = MaterialTheme.typography.bodyLarge, color = colors.faint) }
            } else {
                null
            },
            leadingIcon = leadingIcon,
            trailingIcon = trailingIcon,
            visualTransformation = visualTransformation,
            keyboardOptions = keyboardOptions,
            keyboardActions = keyboardActions,
            shape = RoundedCornerShape(StudioMetrics.CardCorner),
            colors = TextFieldDefaults.colors(
                focusedTextColor = colors.ink,
                unfocusedTextColor = colors.ink,
                disabledTextColor = colors.faint,
                errorTextColor = colors.ink,
                focusedContainerColor = fill,
                unfocusedContainerColor = fill,
                disabledContainerColor = fill,
                errorContainerColor = fill,
                focusedIndicatorColor = Color.Transparent,
                unfocusedIndicatorColor = Color.Transparent,
                disabledIndicatorColor = Color.Transparent,
                errorIndicatorColor = Color.Transparent,
                focusedLabelColor = colors.muted,
                unfocusedLabelColor = colors.muted,
                errorLabelColor = colors.danger,
                cursorColor = colors.ink,
                focusedLeadingIconColor = colors.muted,
                unfocusedLeadingIconColor = colors.muted,
                focusedTrailingIconColor = colors.muted,
                unfocusedTrailingIconColor = colors.muted,
            ),
        )
        if (!supportingText.isNullOrBlank()) {
            Text(
                text = supportingText,
                modifier = Modifier.padding(start = 13.dp, top = 6.dp, end = 13.dp),
                style = MaterialTheme.typography.bodySmall,
                color = if (isError) colors.danger else colors.muted,
            )
        }
    }
}

enum class BadgeTone {
    Neutral,
    Brand,
    Warm,
    Danger,
    Success,
}

/** Slides the sheet around the caller down and then dismisses it. For rows that close the sheet once chosen. */
val LocalSheetClose = staticCompositionLocalOf<() -> Unit> { {} }

/** Room kept free under the content of a sheet, the system bar included. */
private val LocalSheetBottom = compositionLocalOf { 0.dp }

/**
 * For a column that scrolls inside a sheet: up to [max] high, and running on under the system bar
 * to the edge of the screen instead of being cut off above it.
 */
@Composable
fun Modifier.sheetScroll(max: Dp): Modifier {
    val bottom = LocalSheetBottom.current
    return sheetBleed(max).verticalScroll(rememberScrollState()).padding(bottom = bottom)
}

/** The same for a lazy list, which takes [sheetBottom] as the end of its content padding. */
@Composable
fun Modifier.sheetBleed(max: Dp): Modifier {
    val bottom = LocalSheetBottom.current
    return layout { measurable, constraints ->
        val extra = bottom.roundToPx()
        val limit = minOf(constraints.maxHeight, max.roundToPx()) + extra
        val placeable = measurable.measure(constraints.copy(minHeight = 0, maxHeight = limit))
        layout(placeable.width, (placeable.height - extra).coerceAtLeast(0)) { placeable.place(0, 0) }
    }
}

val sheetBottom: Dp
    @Composable get() = LocalSheetBottom.current

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DreaminaBottomSheet(
    onDismissRequest: () -> Unit,
    modifier: Modifier = Modifier,
    title: String? = null,
    subtitle: String? = null,
    horizontalPadding: Dp = StudioMetrics.CardMargin,
    action: (@Composable () -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val motion = DreaminaTheme.motion
    val scope = rememberCoroutineScope()
    val density = LocalDensity.current
    val sheetState = if (motion.on) {
        rememberModalBottomSheetState(skipPartiallyExpanded = true)
    } else {
        remember { SheetState(skipPartiallyExpanded = true, density = density, initialValue = SheetValue.Expanded) }
    }
    val bottom = 20.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    ModalBottomSheet(
        onDismissRequest = onDismissRequest,
        modifier = modifier,
        sheetState = sheetState,
        shape = RoundedCornerShape(topStart = 44.dp, topEnd = 44.dp),
        containerColor = colors.sheet,
        contentColor = colors.ink,
        tonalElevation = 0.dp,
        scrimColor = colors.scrim,
        dragHandle = null,
        contentWindowInsets = { WindowInsets.navigationBars.only(WindowInsetsSides.Horizontal) },
    ) {
        StudioStageMotion()
        val close: () -> Unit = {
            if (motion.on) {
                scope.launch {
                    sheetState.hide()
                    onDismissRequest()
                    // Still here: the caller would not let it go, for example while saving.
                    delay(80)
                    sheetState.show()
                }
            } else {
                onDismissRequest()
            }
        }
        Column(modifier = Modifier.fillMaxWidth()) {
            Box(modifier = Modifier.fillMaxWidth().height(76.dp)) {
                Box(
                    modifier = Modifier
                        .align(Alignment.CenterStart)
                        .padding(start = 16.dp)
                        .size(44.dp)
                        .clip(CircleShape)
                        .clickable(onClick = close)
                        .semantics { contentDescription = "关闭" },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(StudioIcons.Close, contentDescription = null, modifier = Modifier.size(28.dp), tint = colors.ink)
                }
                if (!title.isNullOrBlank()) {
                    Text(
                        text = title,
                        modifier = Modifier.align(Alignment.Center).padding(horizontal = 72.dp).semantics { heading() },
                        style = MaterialTheme.typography.titleLarge,
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (action != null) {
                    Box(Modifier.align(Alignment.CenterEnd).padding(end = 16.dp)) { action() }
                }
            }
            CompositionLocalProvider(LocalStudioFill provides colors.card, LocalSheetClose provides close, LocalSheetBottom provides bottom) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = horizontalPadding)
                        .padding(bottom = bottom),
                ) {
                    if (!subtitle.isNullOrBlank()) {
                        Text(
                            text = subtitle,
                            modifier = Modifier.padding(start = 13.dp, end = 13.dp, bottom = 14.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                    content()
                }
            }
        }
    }
}
