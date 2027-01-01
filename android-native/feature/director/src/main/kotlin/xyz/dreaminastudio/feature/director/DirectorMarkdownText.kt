package xyz.dreaminastudio.feature.director

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioMorph

sealed interface MarkdownBlock {
    data class Heading(val level: Int, val text: String) : MarkdownBlock
    data class FencedCode(val info: String, val code: String, val isClosed: Boolean = true) : MarkdownBlock
    data class Blockquote(val lines: List<String>) : MarkdownBlock
    data class BulletList(val items: List<String>) : MarkdownBlock
    data class OrderedList(val items: List<Pair<Int, String>>) : MarkdownBlock
    data object HorizontalRule : MarkdownBlock
    data class Paragraph(val text: String) : MarkdownBlock
}

sealed interface InlineMarkdownSpan {
    data class Text(val value: String) : InlineMarkdownSpan
    data class Bold(val value: String) : InlineMarkdownSpan
    data class Italic(val value: String) : InlineMarkdownSpan
    data class BoldItalic(val value: String) : InlineMarkdownSpan
    data class Code(val value: String) : InlineMarkdownSpan
    data class Link(val label: String, val url: String) : InlineMarkdownSpan
}

private val HEADING_REGEX = Regex("""^(#{1,4})\s+(.+)$""")
private val HR_REGEX = Regex("""^\s*(?:[-*_]\s*){3,}$""")
private val BULLET_REGEX = Regex("""^\s*[-*+]\s+(.+)$""")
private val ORDERED_REGEX = Regex("""^\s*(\d+)[.)]\s+(.+)$""")
private val FENCE_OPEN_REGEX = Regex("""^\s*```(.*)$""")
private val FENCE_CLOSE_REGEX = Regex("""^\s*```\s*$""")

/**
 * Parses lightweight editorial Markdown into structured blocks for native Compose rendering.
 * Handles unclosed fenced blocks gracefully while streaming.
 */
fun parseMarkdownBlocks(markdown: String): List<MarkdownBlock> {
    if (markdown.isEmpty()) return emptyList()
    val lines = markdown.replace("\r\n", "\n").split('\n')
    val blocks = mutableListOf<MarkdownBlock>()
    var i = 0

    while (i < lines.size) {
        val line = lines[i]
        val trimmed = line.trim()

        if (trimmed.isEmpty()) {
            i += 1
            continue
        }

        val fenceOpen = FENCE_OPEN_REGEX.matchEntire(line)
        if (fenceOpen != null) {
            val info = fenceOpen.groupValues[1].trim()
            val codeLines = mutableListOf<String>()
            i += 1
            var closed = false
            while (i < lines.size) {
                if (FENCE_CLOSE_REGEX.matches(lines[i])) {
                    closed = true
                    i += 1
                    break
                }
                codeLines.add(lines[i])
                i += 1
            }
            blocks.add(
                MarkdownBlock.FencedCode(
                    info = info,
                    code = codeLines.joinToString("\n").trimEnd('\n'),
                    isClosed = closed,
                ),
            )
            continue
        }

        val headingMatch = HEADING_REGEX.matchEntire(trimmed)
        if (headingMatch != null) {
            blocks.add(
                MarkdownBlock.Heading(
                    level = headingMatch.groupValues[1].length.coerceIn(1, 3),
                    text = headingMatch.groupValues[2].trim(),
                ),
            )
            i += 1
            continue
        }

        if (HR_REGEX.matches(trimmed)) {
            blocks.add(MarkdownBlock.HorizontalRule)
            i += 1
            continue
        }

        if (trimmed.startsWith(">")) {
            val quoteLines = mutableListOf<String>()
            while (i < lines.size && lines[i].trimStart().startsWith(">")) {
                quoteLines.add(lines[i].trimStart().removePrefix(">").trimStart())
                i += 1
            }
            blocks.add(MarkdownBlock.Blockquote(quoteLines))
            continue
        }

        if (BULLET_REGEX.matches(line)) {
            val items = mutableListOf<String>()
            while (i < lines.size) {
                val match = BULLET_REGEX.matchEntire(lines[i]) ?: break
                items.add(match.groupValues[1].trim())
                i += 1
            }
            blocks.add(MarkdownBlock.BulletList(items))
            continue
        }

        if (ORDERED_REGEX.matches(line)) {
            val items = mutableListOf<Pair<Int, String>>()
            while (i < lines.size) {
                val match = ORDERED_REGEX.matchEntire(lines[i]) ?: break
                val number = match.groupValues[1].toIntOrNull() ?: (items.size + 1)
                items.add(number to match.groupValues[2].trim())
                i += 1
            }
            blocks.add(MarkdownBlock.OrderedList(items))
            continue
        }

        val paraLines = mutableListOf<String>()
        while (i < lines.size) {
            val current = lines[i]
            val currentTrimmed = current.trim()
            if (currentTrimmed.isEmpty() ||
                FENCE_OPEN_REGEX.matches(current) ||
                HEADING_REGEX.matches(currentTrimmed) ||
                HR_REGEX.matches(currentTrimmed) ||
                currentTrimmed.startsWith(">") ||
                BULLET_REGEX.matches(current) ||
                ORDERED_REGEX.matches(current)
            ) {
                break
            }
            paraLines.add(current)
            i += 1
        }
        if (paraLines.isNotEmpty()) {
            blocks.add(MarkdownBlock.Paragraph(paraLines.joinToString("\n")))
        } else {
            i += 1
        }
    }

    return blocks
}

/**
 * Tokenizes inline markdown spans (`**bold**`, `*italic*`, `` `code` ``, `[label](url)`).
 */
fun parseInlineSpans(text: String): List<InlineMarkdownSpan> {
    if (text.isEmpty()) return emptyList()
    val spans = mutableListOf<InlineMarkdownSpan>()
    val plainBuffer = StringBuilder()

    fun flushPlain() {
        if (plainBuffer.isNotEmpty()) {
            spans.add(InlineMarkdownSpan.Text(plainBuffer.toString()))
            plainBuffer.clear()
        }
    }

    var idx = 0
    while (idx < text.length) {
        // Inline code: `...`
        if (text[idx] == '`') {
            val end = text.indexOf('`', startIndex = idx + 1)
            if (end > idx + 1) {
                flushPlain()
                spans.add(InlineMarkdownSpan.Code(text.substring(idx + 1, end)))
                idx = end + 1
                continue
            }
        }

        // Bold + Italic: ***...***
        if (text.startsWith("***", startIndex = idx)) {
            val end = text.indexOf("***", startIndex = idx + 3)
            if (end > idx + 3) {
                flushPlain()
                spans.add(InlineMarkdownSpan.BoldItalic(text.substring(idx + 3, end)))
                idx = end + 3
                continue
            }
        }

        // Bold: **...** or __...__
        if (text.startsWith("**", startIndex = idx)) {
            val end = text.indexOf("**", startIndex = idx + 2)
            if (end > idx + 2) {
                flushPlain()
                spans.add(InlineMarkdownSpan.Bold(text.substring(idx + 2, end)))
                idx = end + 2
                continue
            }
        }
        if (text.startsWith("__", startIndex = idx)) {
            val end = text.indexOf("__", startIndex = idx + 2)
            if (end > idx + 2) {
                flushPlain()
                spans.add(InlineMarkdownSpan.Bold(text.substring(idx + 2, end)))
                idx = end + 2
                continue
            }
        }

        // Italic: *...*
        if (text[idx] == '*' && !text.startsWith("**", startIndex = idx)) {
            val end = findSingleAsteriskEnd(text, idx + 1)
            if (end > idx + 1) {
                flushPlain()
                spans.add(InlineMarkdownSpan.Italic(text.substring(idx + 1, end)))
                idx = end + 1
                continue
            }
        }

        // Markdown link: [label](url)
        if (text[idx] == '[') {
            val closeBracket = text.indexOf(']', startIndex = idx + 1)
            if (closeBracket > idx + 1 && closeBracket + 1 < text.length && text[closeBracket + 1] == '(') {
                val closeParen = text.indexOf(')', startIndex = closeBracket + 2)
                if (closeParen > closeBracket + 2) {
                    val label = text.substring(idx + 1, closeBracket)
                    val url = text.substring(closeBracket + 2, closeParen).trim()
                    if (url.isNotEmpty()) {
                        flushPlain()
                        spans.add(InlineMarkdownSpan.Link(label = label, url = url))
                        idx = closeParen + 1
                        continue
                    }
                }
            }
        }

        plainBuffer.append(text[idx])
        idx += 1
    }

    flushPlain()
    return spans
}

private fun findSingleAsteriskEnd(text: String, start: Int): Int {
    var pos = start
    while (pos < text.length) {
        if (text[pos] == '*') {
            if (pos + 1 < text.length && text[pos + 1] == '*') {
                pos += 2
                continue
            }
            if (pos > start) return pos
        }
        if (text[pos] == '\n') return -1
        pos += 1
    }
    return -1
}

fun buildInlineAnnotatedString(
    text: String,
    codeBg: Color,
    codeFg: Color,
    linkColor: Color,
): AnnotatedString {
    val spans = parseInlineSpans(text)
    return buildAnnotatedString {
        for (span in spans) {
            when (span) {
                is InlineMarkdownSpan.Text -> append(span.value)
                is InlineMarkdownSpan.Bold -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) {
                    append(span.value)
                }
                is InlineMarkdownSpan.Italic -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) {
                    append(span.value)
                }
                is InlineMarkdownSpan.BoldItalic -> withStyle(
                    SpanStyle(fontWeight = FontWeight.SemiBold, fontStyle = FontStyle.Italic),
                ) {
                    append(span.value)
                }
                is InlineMarkdownSpan.Code -> withStyle(
                    SpanStyle(
                        fontFamily = FontFamily.Monospace,
                        background = codeBg,
                        color = codeFg,
                        fontSize = 13.sp,
                    ),
                ) {
                    append(" ${span.value} ")
                }
                is InlineMarkdownSpan.Link -> withStyle(
                    SpanStyle(
                        color = linkColor,
                        fontWeight = FontWeight.Medium,
                        textDecoration = TextDecoration.Underline,
                    ),
                ) {
                    append(span.label)
                }
            }
        }
    }
}

@Composable
fun DirectorMarkdownText(
    markdown: String,
    onFillPrompt: (String) -> Unit,
    modifier: Modifier = Modifier,
    streaming: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    val length = rememberFlowingLength(markdown, streaming)
    val visible = if (length >= markdown.length) markdown else markdown.take(length)
    val blocks = remember(visible) { parseMarkdownBlocks(visible) }
    // While the text runs, its last few characters are still fading in.
    val soft = if (length < markdown.length) SoftEdge else 0
    val bodyStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.ink)

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        blocks.forEachIndexed { index, block ->
            val edge = if (index == blocks.lastIndex) soft else 0
            when (block) {
                is MarkdownBlock.Heading -> {
                    val style = when (block.level) {
                        1 -> MaterialTheme.typography.titleLarge
                        else -> MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold)
                    }.copy(color = colors.ink)
                    InlineMarkdownText(
                        text = block.text,
                        style = style,
                        soft = edge,
                    )
                }

                is MarkdownBlock.FencedCode -> {
                    PromptCodeCard(
                        info = block.info,
                        code = block.code,
                        soft = edge,
                        onFillPrompt = onFillPrompt,
                    )
                }

                is MarkdownBlock.Blockquote -> {
                    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Box(Modifier.width(2.dp).fillMaxHeight().background(colors.line))
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            block.lines.forEachIndexed { at, line ->
                                InlineMarkdownText(
                                    text = line,
                                    style = bodyStyle.copy(color = colors.muted),
                                    soft = if (at == block.lines.lastIndex) edge else 0,
                                )
                            }
                        }
                    }
                }

                is MarkdownBlock.BulletList -> {
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        block.items.forEachIndexed { at, item ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "•",
                                    style = bodyStyle,
                                )
                                InlineMarkdownText(
                                    text = item,
                                    style = bodyStyle,
                                    modifier = Modifier.weight(1f),
                                    soft = if (at == block.items.lastIndex) edge else 0,
                                )
                            }
                        }
                    }
                }

                is MarkdownBlock.OrderedList -> {
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        block.items.forEachIndexed { at, (num, item) ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "$num.",
                                    style = bodyStyle.copy(fontFeatureSettings = "tnum"),
                                )
                                InlineMarkdownText(
                                    text = item,
                                    style = bodyStyle,
                                    modifier = Modifier.weight(1f),
                                    soft = if (at == block.items.lastIndex) edge else 0,
                                )
                            }
                        }
                    }
                }

                MarkdownBlock.HorizontalRule -> {
                    HorizontalDivider(
                        modifier = Modifier.padding(vertical = 4.dp),
                        thickness = 1.dp,
                        color = colors.line,
                    )
                }

                is MarkdownBlock.Paragraph -> {
                    InlineMarkdownText(
                        text = block.text,
                        style = bodyStyle,
                        soft = edge,
                    )
                }
            }
        }
    }
}

@Composable
private fun InlineMarkdownText(
    text: String,
    style: TextStyle,
    modifier: Modifier = Modifier,
    soft: Int = 0,
) {
    val colors = DreaminaTheme.colors
    val annotated = remember(text, colors.surfaceSoft, colors.brandInk, colors.brand) {
        buildInlineAnnotatedString(
            text = text,
            codeBg = colors.surfaceSoft,
            codeFg = colors.ink,
            linkColor = colors.brand,
        )
    }
    Text(
        text = if (soft > 0) annotated.withSoftEnd(soft, style.color) else annotated,
        style = style,
        modifier = modifier,
    )
}

private const val SoftEdge = 10

/** The last [count] characters go from almost clear to solid, so new text seems to surface. */
private fun AnnotatedString.withSoftEnd(count: Int, ink: Color): AnnotatedString = buildAnnotatedString {
    append(this@withSoftEnd)
    val from = (this@withSoftEnd.length - count).coerceAtLeast(0)
    for (at in from until this@withSoftEnd.length) {
        val left = this@withSoftEnd.length - at
        addStyle(SpanStyle(color = ink.copy(alpha = (left - 0.5f) / count)), at, at + 1)
    }
}

@Composable
private fun PromptCodeCard(
    info: String,
    code: String,
    onFillPrompt: (String) -> Unit,
    soft: Int = 0,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    var copied by remember { mutableStateOf(false) }
    var filled by remember { mutableStateOf(false) }

    LaunchedEffect(copied) {
        if (copied) {
            delay(1600L)
            copied = false
        }
    }
    LaunchedEffect(filled) {
        if (filled) {
            delay(1600L)
            filled = false
        }
    }

    val headerLabel = when {
        info.isBlank() || info.equals("prompt", ignoreCase = true) || info.equals("text", ignoreCase = true) ->
            "提示词"
        else -> info.uppercase()
    }

    Column(Modifier.fillMaxWidth().background(colors.surfaceSoft, MaterialTheme.shapes.medium)) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp, top = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                headerLabel, modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.bodySmall, color = colors.muted,
            )
            CodeAction(if (copied) "已复制" else "复制") {
                copyToClipboard(context, "提示词", code)
                copied = true
            }
            CodeAction(if (filled) "已填入" else "用于创作", strong = true) {
                onFillPrompt(code)
                filled = true
            }
        }
        SelectionContainer {
            Text(
                text = if (soft > 0) AnnotatedString(code).withSoftEnd(soft, colors.ink) else AnnotatedString(code),
                modifier = Modifier.fillMaxWidth().padding(start = 14.dp, end = 14.dp, top = 4.dp, bottom = 14.dp),
                style = MaterialTheme.typography.bodyMedium,
                color = colors.ink,
            )
        }
    }
}

@Composable
private fun CodeAction(label: String, strong: Boolean = false, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    StudioMorph(
        label, Modifier.clip(CircleShape).clickable(onClick = onClick).padding(horizontal = 9.dp, vertical = 9.dp),
    ) {
        Text(
            it, style = MaterialTheme.typography.bodySmall.copy(fontWeight = if (strong) FontWeight.Medium else FontWeight.Normal),
            color = if (strong) colors.ink else colors.muted, maxLines = 1,
        )
    }
}

internal fun copyToClipboard(context: Context, label: String, text: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    clipboard.setPrimaryClip(ClipData.newPlainText(label, text))
}
