package xyz.dreaminastudio.feature.director

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoFixHigh
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import xyz.dreaminastudio.core.designsystem.tactilePress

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
) {
    val colors = DreaminaTheme.colors
    val blocks = remember(markdown) { parseMarkdownBlocks(markdown) }
    val bodyStyle = MaterialTheme.typography.bodyLarge.copy(
        color = colors.ink,
        lineHeight = 23.sp,
    )

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        blocks.forEach { block ->
            when (block) {
                is MarkdownBlock.Heading -> {
                    val style = when (block.level) {
                        1 -> MaterialTheme.typography.titleLarge
                        2 -> MaterialTheme.typography.titleMedium
                        else -> MaterialTheme.typography.titleSmall
                    }.copy(color = colors.ink)
                    InlineMarkdownText(
                        text = block.text,
                        style = style,
                    )
                }

                is MarkdownBlock.FencedCode -> {
                    PromptCodeCard(
                        info = block.info,
                        code = block.code,
                        onFillPrompt = onFillPrompt,
                    )
                }

                is MarkdownBlock.Blockquote -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .background(colors.surfaceSubtle)
                            .padding(vertical = 8.dp, horizontal = 12.dp),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .width(3.dp)
                                .height(20.dp)
                                .clip(RoundedCornerShape(2.dp))
                                .background(colors.warm),
                        )
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            block.lines.forEach { line ->
                                InlineMarkdownText(
                                    text = line,
                                    style = bodyStyle.copy(color = colors.muted),
                                )
                            }
                        }
                    }
                }

                is MarkdownBlock.BulletList -> {
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        block.items.forEach { item ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "•",
                                    style = bodyStyle.copy(
                                        color = colors.warm,
                                        fontWeight = FontWeight.Bold,
                                    ),
                                )
                                InlineMarkdownText(
                                    text = item,
                                    style = bodyStyle,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }

                is MarkdownBlock.OrderedList -> {
                    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        block.items.forEach { (num, item) ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "$num.",
                                    style = bodyStyle.copy(
                                        color = colors.warmInk,
                                        fontWeight = FontWeight.SemiBold,
                                        fontFeatureSettings = "tnum",
                                    ),
                                )
                                InlineMarkdownText(
                                    text = item,
                                    style = bodyStyle,
                                    modifier = Modifier.weight(1f),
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
) {
    val colors = DreaminaTheme.colors
    val annotated = remember(text, colors.surfaceSoft, colors.brandInk, colors.brand) {
        buildInlineAnnotatedString(
            text = text,
            codeBg = colors.surfaceSoft,
            codeFg = colors.brandInk,
            linkColor = colors.brand,
        )
    }
    Text(
        text = annotated,
        style = style,
        modifier = modifier,
    )
}

@Composable
private fun PromptCodeCard(
    info: String,
    code: String,
    onFillPrompt: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    var copied by remember(code) { mutableStateOf(false) }
    var filled by remember(code) { mutableStateOf(false) }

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

    val cardBg = if (colors.isDark) colors.surfaceElevated else colors.warmSoft.copy(alpha = 0.45f)
    val cardBorder = if (colors.isDark) colors.warmLine.copy(alpha = 0.6f) else colors.warmLine

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = cardBg,
        border = BorderStroke(1.dp, cardBorder),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(if (colors.isDark) colors.warmSoft.copy(alpha = 0.45f) else colors.warmSoft)
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = headerLabel,
                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.warmInk,
                )

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    val copyColor by animateColorAsState(
                        targetValue = if (copied) colors.success else colors.muted,
                        animationSpec = tween(180),
                        label = "promptCopyColor",
                    )
                    TextButton(
                        onClick = {
                            copyToClipboard(context, "提示词", code)
                            copied = true
                        },
                        modifier = Modifier
                            .height(30.dp)
                            .tactilePress(),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                        colors = ButtonDefaults.textButtonColors(contentColor = copyColor),
                    ) {
                        Icon(
                            imageVector = if (copied) Icons.Rounded.Check else Icons.Rounded.ContentCopy,
                            contentDescription = null,
                            modifier = Modifier.size(13.dp),
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text(
                            text = if (copied) "已复制" else "复制",
                            style = MaterialTheme.typography.labelSmall,
                        )
                    }

                    val fillBg by animateColorAsState(
                        targetValue = if (filled) colors.successSoft else colors.ink,
                        animationSpec = tween(180),
                        label = "promptFillBg",
                    )
                    val fillFg by animateColorAsState(
                        targetValue = if (filled) colors.success else colors.onInk,
                        animationSpec = tween(180),
                        label = "promptFillFg",
                    )
                    Surface(
                        onClick = {
                            onFillPrompt(code)
                            filled = true
                        },
                        modifier = Modifier.tactilePress(),
                        shape = RoundedCornerShape(8.dp),
                        color = fillBg,
                        contentColor = fillFg,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                imageVector = if (filled) Icons.Rounded.Check else Icons.Rounded.AutoFixHigh,
                                contentDescription = null,
                                modifier = Modifier.size(13.dp),
                            )
                            Text(
                                text = if (filled) "已填入" else "填入创作台",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                            )
                        }
                    }
                }
            }

            SelectionContainer {
                Text(
                    text = code,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    style = MaterialTheme.typography.bodyMedium.copy(
                        color = colors.ink,
                        lineHeight = 21.sp,
                    ),
                )
            }
        }
    }
}

internal fun copyToClipboard(context: Context, label: String, text: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    clipboard.setPrimaryClip(ClipData.newPlainText(label, text))
}
