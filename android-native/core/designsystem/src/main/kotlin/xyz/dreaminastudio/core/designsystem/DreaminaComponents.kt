package xyz.dreaminastudio.core.designsystem

import androidx.compose.foundation.layout.heightIn
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.SheetState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp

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
    containerColor: Color = DreaminaTheme.colors.surface,
    borderColor: Color = DreaminaTheme.colors.line,
    contentPadding: PaddingValues = PaddingValues(16.dp),
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    val appearance = LocalAppearanceSettings.current
    val isFrosted = appearance.wallpaperPreset != xyz.dreaminastudio.core.model.WallpaperPreset.PURE_MINIMAL
    val resolvedContainer = if (isFrosted && containerColor == colors.surface) {
        colors.glassSurface
    } else {
        containerColor
    }
    val shape = RoundedCornerShape(16.dp)
    val border = if (isFrosted && borderColor == colors.line) {
        BorderStroke(
            1.dp,
            Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        )
    } else {
        BorderStroke(1.dp, borderColor)
    }
    if (onClick != null) {
        val interactionSource = remember { MutableInteractionSource() }
        Surface(
            onClick = onClick,
            modifier = modifier.tactilePress(enabled = true, interactionSource = interactionSource),
            shape = shape,
            color = resolvedContainer,
            border = border,
            interactionSource = interactionSource,
        ) {
            Column(
                modifier = Modifier.padding(contentPadding),
                content = content,
            )
        }
    } else {
        Surface(
            modifier = modifier,
            shape = shape,
            color = resolvedContainer,
            border = border,
        ) {
            Column(
                modifier = Modifier.padding(contentPadding),
                content = content,
            )
        }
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
            .readyHighlight(isInteractive)
            .tactilePress(enabled = isInteractive, interactionSource = interactionSource),
        enabled = isInteractive,
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = colors.brand,
            contentColor = colors.onBrand,
            disabledContainerColor = colors.surfaceSubtle.copy(alpha = 1f),
            disabledContentColor = colors.muted,
        ),
        contentPadding = PaddingValues(horizontal = 18.dp, vertical = 12.dp),
        interactionSource = interactionSource,
    ) {
        if (loading) {
            CircularProgressIndicator(
                modifier = Modifier.size(18.dp),
                strokeWidth = 2.dp,
                color = colors.brandInk,
            )
            Spacer(modifier = Modifier.width(8.dp))
        } else if (leadingIcon != null) {
            leadingIcon()
            Spacer(modifier = Modifier.width(8.dp))
        }
        Text(
            text = text,
            style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
        )
    }
}

@Composable
fun DreaminaSecondaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    loading: Boolean = false,
    containerColor: Color = DreaminaTheme.colors.surface,
    contentColor: Color = DreaminaTheme.colors.ink,
    borderColor: Color = DreaminaTheme.colors.line,
    leadingIcon: (@Composable () -> Unit)? = null,
) {
    val isInteractive = enabled && !loading
    val interactionSource = remember { MutableInteractionSource() }
    OutlinedButton(
        onClick = onClick,
        modifier = modifier
            .heightIn(min = 48.dp)
            .tactilePress(enabled = isInteractive, interactionSource = interactionSource),
        enabled = isInteractive,
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, if (enabled) borderColor else DreaminaTheme.colors.lineSoft),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = containerColor,
            contentColor = contentColor,
            disabledContentColor = DreaminaTheme.colors.faint,
        ),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp),
        interactionSource = interactionSource,
    ) {
        if (loading) {
            CircularProgressIndicator(
                modifier = Modifier.size(16.dp),
                strokeWidth = 2.dp,
                color = contentColor,
            )
            Spacer(modifier = Modifier.width(8.dp))
        } else if (leadingIcon != null) {
            leadingIcon()
            Spacer(modifier = Modifier.width(6.dp))
        }
        Text(
            text = text,
            style = MaterialTheme.typography.labelLarge,
        )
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
    val interactions = remember { MutableInteractionSource() }
    val focused by interactions.collectIsFocusedAsState()
    val lift by animateFloatAsState(
        if (focused && DreaminaTheme.appearance.enableMotionEffects) 1f else 0f,
        animationSpec = spring(dampingRatio = 0.72f, stiffness = 550f), label = "fieldLift",
    )
    Column(modifier = modifier) {
        OutlinedTextField(
            value = value,
            onValueChange = onValueChange,
            interactionSource = interactions,
            modifier = Modifier.fillMaxWidth().graphicsLayer {
                translationY = -2.dp.toPx() * lift
                scaleX = 1f + lift * 0.009f
                scaleY = 1f + lift * 0.009f
            },
            enabled = enabled,
            singleLine = singleLine,
            isError = isError,
            label = {
                Text(
                    text = label,
                    style = MaterialTheme.typography.bodyMedium,
                )
            },
            placeholder = if (placeholder.isNotEmpty()) {
                {
                    Text(
                        text = placeholder,
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.faint,
                    )
                }
            } else {
                null
            },
            leadingIcon = leadingIcon,
            trailingIcon = trailingIcon,
            visualTransformation = visualTransformation,
            keyboardOptions = keyboardOptions,
            keyboardActions = keyboardActions,
            shape = RoundedCornerShape(13.dp),
            colors = OutlinedTextFieldDefaults.colors(
                focusedTextColor = colors.ink,
                unfocusedTextColor = colors.ink,
                disabledTextColor = colors.faint,
                focusedContainerColor = colors.surface,
                unfocusedContainerColor = colors.surfaceSoft,
                disabledContainerColor = colors.surfaceSoft,
                focusedBorderColor = colors.brand,
                unfocusedBorderColor = colors.line,
                errorBorderColor = colors.danger,
                focusedLabelColor = colors.brandInk,
                unfocusedLabelColor = colors.muted,
                errorLabelColor = colors.danger,
                cursorColor = colors.brand,
            ),
        )
        if (!supportingText.isNullOrBlank()) {
            Text(
                text = supportingText,
                modifier = Modifier.padding(start = 4.dp, top = 4.dp),
                style = MaterialTheme.typography.labelMedium,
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
    val (bg, fg, border) = when (tone) {
        BadgeTone.Neutral -> Triple(colors.surfaceSoft, colors.muted, colors.line)
        BadgeTone.Brand -> Triple(colors.brandSoft, colors.brandInk, colors.brandLine)
        BadgeTone.Warm -> Triple(colors.warmSoft, colors.warmInk, colors.warmLine)
        BadgeTone.Danger -> Triple(colors.dangerSoft, colors.dangerInk, colors.dangerLine)
        BadgeTone.Success -> Triple(colors.successSoft, colors.success, colors.successLine)
    }

    Surface(
        modifier = modifier,
        shape = CircleShape,
        color = bg,
        border = BorderStroke(1.dp, border),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center,
        ) {
            Text(
                text = text,
                style = MaterialTheme.typography.labelMedium,
                color = fg,
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DreaminaBottomSheet(
    onDismissRequest: () -> Unit,
    modifier: Modifier = Modifier,
    title: String? = null,
    subtitle: String? = null,
    sheetState: SheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = DreaminaTheme.colors
    ModalBottomSheet(
        onDismissRequest = onDismissRequest,
        modifier = modifier,
        sheetState = sheetState,
        shape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp),
        containerColor = colors.surface.copy(alpha = 1f),
        contentColor = colors.ink,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
        ) {
            if (!title.isNullOrBlank()) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.ink,
                )
                if (!subtitle.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }
                Spacer(modifier = Modifier.height(16.dp))
            }
            content()
        }
    }
}
