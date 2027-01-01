package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.SheetState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

/**
 * Spring-animated tactile press micro-interaction (`0.97f` scale while pressed).
 *
 * When [interactionSource] is supplied, press state is observed directly from that source
 * (ideal for Material `Button` / `Surface(onClick = ...)`). Otherwise an internal
 * [MutableInteractionSource] observes pointer down/up on [PointerEventPass.Initial]
 * without consuming child click gestures.
 */
fun Modifier.tactilePress(
    enabled: Boolean = true,
    interactionSource: MutableInteractionSource? = null,
): Modifier = composed {
    if (!DreaminaTheme.appearance.enableMotionEffects) return@composed this
    val resolvedSource = interactionSource ?: remember { MutableInteractionSource() }
    val isPressed by resolvedSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (enabled && isPressed) 0.957f else 1f,
        animationSpec = spring(dampingRatio = if (isPressed) 0.88f else 0.55f, stiffness = 810f),
        label = "tactilePressScale",
    )

    val pointerModifier = if (interactionSource == null && enabled) {
        Modifier.pointerInput(resolvedSource, enabled) {
            awaitEachGesture {
                val down = awaitFirstDown(
                    requireUnconsumed = false,
                    pass = PointerEventPass.Initial,
                )
                val press = PressInteraction.Press(down.position)
                resolvedSource.tryEmit(press)
                val up = waitForUpOrCancellation(pass = PointerEventPass.Initial)
                if (up != null) {
                    resolvedSource.tryEmit(PressInteraction.Release(press))
                } else {
                    resolvedSource.tryEmit(PressInteraction.Cancel(press))
                }
            }
        }
    } else {
        Modifier
    }

    this
        .then(pointerModifier)
        .graphicsLayer {
            scaleX = scale
            scaleY = scale
        }
}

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
        Surface(onClick = onClick, modifier = modifier, shape = shape, color = fill, border = border, content = body)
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
    val isInteractive = enabled && !loading
    val interactionSource = remember { MutableInteractionSource() }
    Button(
        onClick = onClick,
        modifier = modifier
            .heightIn(min = 48.dp)
            .tactilePress(enabled = isInteractive, interactionSource = interactionSource),
        enabled = isInteractive,
        shape = CircleShape,
        colors = ButtonDefaults.buttonColors(
            containerColor = colors.ink,
            contentColor = colors.onInk,
            disabledContainerColor = if (loading) colors.ink else colors.lineHover,
            disabledContentColor = if (colors.isDark && !loading) colors.faint else colors.onInk,
        ),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 12.dp),
        interactionSource = interactionSource,
    ) {
        if (loading) {
            CircularProgressIndicator(modifier = Modifier.size(17.dp), strokeWidth = 1.8.dp, color = colors.onInk)
            Spacer(modifier = Modifier.width(8.dp))
        } else if (leadingIcon != null) {
            leadingIcon()
            Spacer(modifier = Modifier.width(7.dp))
        }
        Text(text = text, style = MaterialTheme.typography.labelLarge, maxLines = 1)
    }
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
    val isInteractive = enabled && !loading
    val fill = if (containerColor == Color.Unspecified) studioFill() else containerColor
    val interactionSource = remember { MutableInteractionSource() }
    Button(
        onClick = onClick,
        modifier = modifier
            .heightIn(min = 48.dp)
            .tactilePress(enabled = isInteractive, interactionSource = interactionSource),
        enabled = isInteractive,
        shape = CircleShape,
        border = if (borderColor == Color.Unspecified) null else BorderStroke(1.dp, borderColor),
        colors = ButtonDefaults.buttonColors(
            containerColor = fill,
            contentColor = contentColor,
            disabledContainerColor = fill,
            disabledContentColor = DreaminaTheme.colors.faint,
        ),
        contentPadding = PaddingValues(horizontal = 18.dp, vertical = 12.dp),
        interactionSource = interactionSource,
    ) {
        if (loading) {
            CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 1.8.dp, color = contentColor)
            Spacer(modifier = Modifier.width(8.dp))
        } else if (leadingIcon != null) {
            leadingIcon()
            Spacer(modifier = Modifier.width(7.dp))
        }
        Text(text = text, style = MaterialTheme.typography.labelLarge, maxLines = 1)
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

@Composable
fun DreaminaStatusBadge(
    text: String,
    modifier: Modifier = Modifier,
    tone: BadgeTone = BadgeTone.Neutral,
) {
    val colors = DreaminaTheme.colors
    val (bg, fg) = when (tone) {
        BadgeTone.Neutral -> colors.surfaceSubtle to colors.muted
        BadgeTone.Brand -> colors.brandSoft to colors.brandInk
        BadgeTone.Warm -> colors.warmSoft to colors.warmInk
        BadgeTone.Danger -> colors.dangerSoft to colors.dangerInk
        BadgeTone.Success -> colors.successSoft to colors.success
    }
    Text(
        text = text,
        modifier = modifier.background(bg, CircleShape).padding(horizontal = 8.dp, vertical = 2.5.dp),
        style = MaterialTheme.typography.labelSmall,
        color = fg,
        maxLines = 1,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DreaminaBottomSheet(
    onDismissRequest: () -> Unit,
    modifier: Modifier = Modifier,
    title: String? = null,
    subtitle: String? = null,
    sheetState: SheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
    horizontalPadding: Dp = StudioMetrics.CardMargin,
    action: (@Composable () -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val scope = rememberCoroutineScope()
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
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Box(modifier = Modifier.fillMaxWidth().height(76.dp)) {
                Box(
                    modifier = Modifier
                        .align(Alignment.CenterStart)
                        .padding(start = 16.dp)
                        .size(44.dp)
                        .clip(CircleShape)
                        .clickable {
                            scope.launch { sheetState.hide() }.invokeOnCompletion { onDismissRequest() }
                        }
                        .semantics { contentDescription = "关闭" },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(StudioIcons.Close, contentDescription = null, modifier = Modifier.size(24.dp), tint = colors.ink)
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
            CompositionLocalProvider(LocalStudioFill provides colors.card) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = horizontalPadding)
                        .padding(bottom = 20.dp),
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
