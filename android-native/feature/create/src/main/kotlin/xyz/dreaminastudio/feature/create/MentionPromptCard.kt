package xyz.dreaminastudio.feature.create

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.ui.focus.onFocusChanged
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

    val headerLabelColor by animateColorAsState(
        targetValue = if (isFocused) colors.brandInk else colors.ink,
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
            AgentTaskType.IMAGE2VIDEO.raw -> "画面中的人和镜头怎么动？"
            AgentTaskType.MULTIMODAL2VIDEO.raw -> "描述画面，用 @ 引用图片、视频或音频…"
            AgentTaskType.FRAMES2VIDEO.raw -> "描述从首帧到尾帧的变化…"
            AgentTaskType.MULTIFRAME2VIDEO.raw -> "描述关键帧之间的过渡…"
            AgentTaskType.TEXT2IMAGE.raw -> "描述主体、构图、光线和风格…"
            AgentTaskType.IMAGE2IMAGE.raw -> "哪些细节要保留，哪些要改变？"
            else -> "描述场景、人物动作和镜头运动…"
        }
    }

    val headerLabel = when (taskType) {
        AgentTaskType.FRAMES2VIDEO.raw,
        AgentTaskType.MULTIFRAME2VIDEO.raw,
        -> "镜头过渡"
        else -> "提示词"
    }

    val cardShape = RoundedCornerShape(18.dp)
    DreaminaGlassCard(
        modifier = modifier.fillMaxWidth().border(
            width = if (isFocused) 1.5.dp else 1.dp,
            color = if (isFocused) colors.brand else colors.line,
            shape = cardShape,
        ),
        shape = cardShape,
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = headerLabel,
                style = MaterialTheme.typography.titleMedium,
                color = headerLabelColor,
            )

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text("${prompt.length} 字", style = MaterialTheme.typography.labelMedium, color = colors.faint)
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
                        color = Color.Transparent,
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
                .defaultMinSize(minHeight = 108.dp),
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
                    .defaultMinSize(minHeight = 108.dp)
                    .onFocusChanged { isFocused = it.isFocused },
                maxLines = 10,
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
