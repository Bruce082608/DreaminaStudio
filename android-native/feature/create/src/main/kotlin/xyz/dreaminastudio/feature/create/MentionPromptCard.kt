package xyz.dreaminastudio.feature.create

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Audiotrack
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material.icons.rounded.AlternateEmail
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentTaskType

data class MentionChipItem(
    val tag: String,
    val mediaType: String,
    val name: String,
)

private val MENTION_TOKEN_REGEX = Regex("@(?:图|视频|音频)\\d+")

private class MentionHighlightTransformation(
    private val highlightColor: Color,
    private val highlightBg: Color,
) : VisualTransformation {
    override fun filter(text: AnnotatedString): TransformedText {
        val raw = text.text
        if (raw.isEmpty() || !raw.contains('@')) {
            return TransformedText(text, OffsetMapping.Identity)
        }
        val annotated = buildAnnotatedString {
            append(raw)
            MENTION_TOKEN_REGEX.findAll(raw).forEach { match ->
                addStyle(
                    style = SpanStyle(
                        color = highlightColor,
                        fontWeight = FontWeight.SemiBold,
                        background = highlightBg,
                    ),
                    start = match.range.first,
                    end = match.range.last + 1,
                )
            }
        }
        return TransformedText(annotated, OffsetMapping.Identity)
    }
}

@Composable
fun MentionPromptCard(
    prompt: String,
    taskType: String,
    onPromptChange: (String) -> Unit,
    mentionChips: List<MentionChipItem>,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    var isFocused by remember { mutableStateOf(false) }

    var fieldValue by remember {
        mutableStateOf(TextFieldValue(text = prompt, selection = TextRange(prompt.length)))
    }
    LaunchedEffect(prompt) {
        if (fieldValue.text != prompt) {
            fieldValue = TextFieldValue(
                text = prompt,
                selection = TextRange(prompt.length),
            )
        }
    }

    val focusGlowAlpha by animateFloatAsState(
        targetValue = if (isFocused) 1f else 0f,
        animationSpec = tween(durationMillis = 220),
        label = "promptCardFocusGlow",
    )
    val focusShadowElevation by animateDpAsState(
        targetValue = if (isFocused) 12.dp else 2.dp,
        animationSpec = tween(durationMillis = 220),
        label = "promptCardShadow",
    )
    val headerLabelColor by animateColorAsState(
        targetValue = if (isFocused) colors.brandInk else colors.muted,
        animationSpec = tween(durationMillis = 180),
        label = "promptCardHeaderColor",
    )

    val transformation = remember(colors.brandInk, colors.brandSoft) {
        MentionHighlightTransformation(
            highlightColor = colors.brandInk,
            highlightBg = colors.brandSoft,
        )
    }

    val placeholderText = remember(taskType) {
        when (taskType) {
            AgentTaskType.IMAGE2VIDEO.raw -> "描述镜头运动、角色动作、光影氛围与画面演变…"
            AgentTaskType.MULTIMODAL2VIDEO.raw -> "输入创意描述，点按下方 @标签 引用已上传的图片、视频或音频…"
            AgentTaskType.FRAMES2VIDEO.raw -> "描述首帧到尾帧之间的运镜衔接、动作过渡与节奏变化…"
            AgentTaskType.MULTIFRAME2VIDEO.raw -> "描述两张关键帧之间的镜头过渡、运动轨迹与氛围变化…"
            AgentTaskType.TEXT2IMAGE.raw -> "描述画面主体、构图视角、色彩光线与艺术质感…"
            AgentTaskType.IMAGE2IMAGE.raw -> "描述基于参考图的风格迁移、局部改造或细节重构方向…"
            else -> "描述画面主体、镜头语言、风格质感与情绪氛围…"
        }
    }

    val headerLabel = when (taskType) {
        AgentTaskType.FRAMES2VIDEO.raw,
        AgentTaskType.MULTIFRAME2VIDEO.raw,
        -> "运镜与过渡提示词"
        AgentTaskType.MULTIMODAL2VIDEO.raw -> "多模态导演提示词"
        else -> "创意提示词"
    }

    val cardShape = RoundedCornerShape(24.dp)
    val focusGlowModifier = if (focusGlowAlpha > 0.01f) {
        Modifier.border(
            width = 1.4.dp,
            brush = Brush.linearGradient(
                colors = listOf(
                    colors.brand.copy(alpha = 0.58f * focusGlowAlpha),
                    colors.ambientGlowSecondary.copy(alpha = 0.36f * focusGlowAlpha),
                    colors.brandLine.copy(alpha = 0.48f * focusGlowAlpha),
                ),
            ),
            shape = cardShape,
        )
    } else {
        Modifier
    }

    DreaminaGlassCard(
        modifier = modifier
            .fillMaxWidth()
            .shadow(
                elevation = focusShadowElevation,
                shape = cardShape,
                ambientColor = colors.brand.copy(alpha = if (isFocused) 0.16f else 0.05f),
                spotColor = colors.brand.copy(alpha = if (isFocused) 0.24f else 0.06f),
                clip = false,
            )
            .then(focusGlowModifier),
        shape = cardShape,
        containerColor = if (isFocused) colors.glassSurfaceStrong else colors.glassSurface,
        contentPadding = PaddingValues(horizontal = 18.dp, vertical = 16.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = headerLabel,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                color = headerLabelColor,
            )

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    shape = CircleShape,
                    color = colors.surfaceSubtle.copy(alpha = 0.72f),
                    border = BorderStroke(0.5.dp, colors.lineSoft),
                ) {
                    Text(
                        text = "${prompt.length} 字",
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                    )
                }
                AnimatedVisibility(
                    visible = prompt.isNotEmpty(),
                    enter = fadeIn(),
                    exit = fadeOut(),
                ) {
                    Surface(
                        onClick = {
                            fieldValue = TextFieldValue("")
                            onPromptChange("")
                        },
                        modifier = Modifier.tactilePress(),
                        shape = CircleShape,
                        color = colors.surfaceSubtle,
                        border = BorderStroke(0.75.dp, colors.line),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(3.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Close,
                                contentDescription = "清空提示词",
                                modifier = Modifier.size(12.dp),
                                tint = colors.muted,
                            )
                            Text(
                                text = "清空",
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.muted,
                            )
                        }
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 128.dp),
        ) {
            if (fieldValue.text.isEmpty()) {
                Text(
                    text = placeholderText,
                    style = MaterialTheme.typography.bodyLarge,
                    color = colors.faint,
                )
            }
            BasicTextField(
                value = fieldValue,
                onValueChange = { updated ->
                    fieldValue = updated
                    if (updated.text != prompt) {
                        onPromptChange(updated.text)
                    }
                },
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 128.dp)
                    .onFocusChanged { isFocused = it.isFocused },
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink),
                cursorBrush = SolidColor(colors.brand),
                visualTransformation = transformation,
            )
        }

        if (mentionChips.isNotEmpty()) {
            Spacer(modifier = Modifier.height(12.dp))
            HorizontalDivider(thickness = 0.75.dp, color = colors.lineSoft)
            Spacer(modifier = Modifier.height(10.dp))
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                    modifier = Modifier.padding(end = 2.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.AlternateEmail,
                        contentDescription = null,
                        modifier = Modifier.size(13.dp),
                        tint = colors.brandInk,
                    )
                    Text(
                        text = "快速引用",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }

                mentionChips.forEach { chip ->
                    val chipIcon = when (chip.mediaType) {
                        "video" -> Icons.Outlined.Videocam
                        "audio" -> Icons.Outlined.Audiotrack
                        else -> Icons.Outlined.Image
                    }
                    Surface(
                        onClick = {
                            val currentText = fieldValue.text
                            val selStart = fieldValue.selection.start.coerceIn(0, currentText.length)
                            val selEnd = fieldValue.selection.end.coerceIn(0, currentText.length)
                            val start = minOf(selStart, selEnd)
                            val end = maxOf(selStart, selEnd)
                            val before = currentText.substring(0, start)
                            val after = currentText.substring(end)
                            val leadingSpace = if (before.isNotEmpty() && !before.last().isWhitespace()) " " else ""
                            val trailingSpace = if (after.isEmpty() || !after.first().isWhitespace()) " " else ""
                            val insertion = "$leadingSpace${chip.tag}$trailingSpace"
                            val nextText = before + insertion + after
                            val nextCursor = (before.length + insertion.length).coerceAtMost(nextText.length)
                            fieldValue = TextFieldValue(
                                text = nextText,
                                selection = TextRange(nextCursor),
                            )
                            onPromptChange(nextText)
                        },
                        modifier = Modifier.tactilePress(),
                        shape = CircleShape,
                        color = colors.brandSoft.copy(alpha = 0.92f),
                        border = BorderStroke(0.75.dp, colors.brandLine),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                imageVector = chipIcon,
                                contentDescription = null,
                                modifier = Modifier.size(13.dp),
                                tint = colors.brandInk,
                            )
                            Text(
                                text = chip.tag,
                                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                color = colors.brandInk,
                            )
                        }
                    }
                }
            }
        }
    }
}
