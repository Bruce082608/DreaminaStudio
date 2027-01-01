package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.OffsetMapping
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.input.TransformedText
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.AgentTaskType

data class MentionChipItem(
    val tag: String,
    val mediaType: String,
    val name: String,
)

private val MENTION_TOKEN_REGEX = Regex("@(?:图|视频|音频)\\d+")

private class MentionHighlightTransformation(
    private val highlightColor: Color,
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
                    style = SpanStyle(color = highlightColor, fontWeight = FontWeight.Medium),
                    start = match.range.first,
                    end = match.range.last + 1,
                )
            }
        }
        return TransformedText(annotated, OffsetMapping.Identity)
    }
}

/** The prompt text with its cursor, so that a reference can be inserted where the person is writing. */
@Stable
class PromptFieldState internal constructor(initial: String, private val report: (String) -> Unit) {
    internal var value by mutableStateOf(TextFieldValue(text = initial, selection = TextRange(initial.length)))

    internal fun edit(next: TextFieldValue) {
        val changed = next.text != value.text
        value = next
        if (changed) report(next.text)
    }

    fun clear() = edit(TextFieldValue(""))

    fun insert(tag: String) {
        val text = value.text
        val first = value.selection.start.coerceIn(0, text.length)
        val second = value.selection.end.coerceIn(0, text.length)
        val before = text.substring(0, minOf(first, second))
        val after = text.substring(maxOf(first, second))
        val leading = if (before.isNotEmpty() && !before.last().isWhitespace()) " " else ""
        val trailing = if (after.isEmpty() || !after.first().isWhitespace()) " " else ""
        val insertion = "$leading$tag$trailing"
        val next = before + insertion + after
        edit(TextFieldValue(text = next, selection = TextRange((before.length + insertion.length).coerceAtMost(next.length))))
    }
}

@Composable
fun rememberPromptFieldState(prompt: String, onPromptChange: (String) -> Unit): PromptFieldState {
    val report by rememberUpdatedState(onPromptChange)
    val state = remember { PromptFieldState(prompt) { report(it) } }
    LaunchedEffect(prompt) {
        if (state.value.text != prompt) {
            state.value = TextFieldValue(text = prompt, selection = TextRange(prompt.length))
        }
    }
    return state
}

internal fun promptPlaceholder(taskType: String): String = when (taskType) {
    AgentTaskType.IMAGE2VIDEO.raw -> "画面怎么动？"
    AgentTaskType.MULTIMODAL2VIDEO.raw -> "描述画面，用 @ 引用素材"
    AgentTaskType.FRAMES2VIDEO.raw -> "从首帧怎么变到尾帧？"
    AgentTaskType.MULTIFRAME2VIDEO.raw -> "关键帧之间怎么过渡？"
    AgentTaskType.TEXT2IMAGE.raw -> "描述你想要的图片"
    AgentTaskType.IMAGE2IMAGE.raw -> "保留什么，改变什么？"
    else -> "描述你想拍的画面"
}

@Composable
fun PromptField(
    state: PromptFieldState,
    placeholder: String,
    maxLines: Int,
    onFocusChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val transformation = remember(colors.brandInk) { MentionHighlightTransformation(colors.brandInk) }
    BasicTextField(
        value = state.value,
        onValueChange = state::edit,
        modifier = modifier
            .fillMaxWidth()
            .onFocusChanged { onFocusChange(it.isFocused) }
            .semantics { contentDescription = "提示词" },
        maxLines = maxLines,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink),
        cursorBrush = SolidColor(colors.ink),
        visualTransformation = transformation,
        decorationBox = { inner ->
            Box {
                if (state.value.text.isEmpty()) {
                    Text(
                        placeholder, style = MaterialTheme.typography.bodyLarge, color = colors.faint,
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                }
                inner()
            }
        },
    )
}

/** The uploaded references, ready to be dropped into the sentence. */
@Composable
internal fun MentionChips(chips: List<MentionChipItem>, onInsert: (String) -> Unit, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        chips.forEach { chip ->
            Box(
                Modifier
                    .height(32.dp)
                    .clip(CircleShape)
                    .background(colors.surfaceSoft)
                    .clickable(onClickLabel = "插入 ${chip.name}") { onInsert(chip.tag) }
                    .padding(horizontal = 12.dp),
                contentAlignment = Alignment.Center,
            ) { Text(chip.tag, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Normal), color = colors.brandInk) }
        }
    }
}
