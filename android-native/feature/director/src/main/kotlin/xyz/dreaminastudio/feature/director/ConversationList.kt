package xyz.dreaminastudio.feature.director

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioBackButton
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioPanelShape
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSearchField
import xyz.dreaminastudio.core.designsystem.StudioSectionTitle
import xyz.dreaminastudio.core.designsystem.quietClick
import xyz.dreaminastudio.core.designsystem.studioItem
import xyz.dreaminastudio.core.model.DirectorConversationSummary

/** What can be done with a saved conversation, wherever it is listed. */
class ConversationActions(
    val open: (String) -> Unit,
    val togglePin: (String, Boolean) -> Unit,
    val rename: (String, String) -> Unit,
    val delete: (String) -> Unit,
)

/** Remembers which conversation is being renamed or deleted. */
class ConversationEdits {
    internal var renaming by mutableStateOf<DirectorConversationSummary?>(null)
    internal var deleting by mutableStateOf<DirectorConversationSummary?>(null)
}

@Composable
fun rememberConversationEdits(): ConversationEdits = remember { ConversationEdits() }

/** 置顶 and 最近对话, one plain line each. Press and hold a line for its menu. */
fun LazyListScope.conversationRows(
    conversations: List<DirectorConversationSummary>,
    activeConversationId: String,
    edits: ConversationEdits,
    actions: ConversationActions,
    showTime: Boolean = false,
    recentTitle: String = "最近对话",
) {
    val pinned = conversations.filter { it.isPinned }
    val recent = conversations.filterNot { it.isPinned }
    if (pinned.isNotEmpty()) {
        item(key = "pinned-title") { ConversationHeading("已置顶", studioItem()) }
        // One key in both groups: a row travels from one to the other when it is pinned.
        items(pinned, key = { "conversation-${it.id}" }) {
            ConversationRow(it, it.id == activeConversationId, edits, actions, showTime, studioItem())
        }
    }
    if (recent.isNotEmpty()) {
        item(key = "recent-title") { ConversationHeading(recentTitle, studioItem()) }
        items(recent, key = { "conversation-${it.id}" }) {
            ConversationRow(it, it.id == activeConversationId, edits, actions, showTime, studioItem())
        }
    }
}

@Composable
private fun ConversationHeading(text: String, modifier: Modifier) {
    StudioSectionTitle(text, modifier.padding(start = StudioMetrics.ListInset, end = StudioMetrics.ListInset, top = 10.dp))
}

@Composable
private fun ConversationRow(
    conversation: DirectorConversationSummary,
    active: Boolean,
    edits: ConversationEdits,
    actions: ConversationActions,
    showTime: Boolean,
    modifier: Modifier,
    inset: Dp = StudioMetrics.ListInset,
) {
    val colors = DreaminaTheme.colors
    var menuOpen by remember { mutableStateOf(false) }
    val fill by animateColorAsState(if (active) colors.drawerCard else colors.drawerCard.copy(alpha = 0f), DreaminaTheme.motion.tint(), label = "active")
    Box(modifier.padding(horizontal = 12.dp)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = StudioMetrics.ListRow)
                .clip(MaterialTheme.shapes.medium)
                .drawBehind { drawRect(fill) }
                .quietClick({ actions.open(conversation.id) }, { menuOpen = true })
                .padding(start = inset - 12.dp, end = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                if (conversation.isPinned) StudioIcons.Pin else StudioIcons.Chat,
                contentDescription = null, modifier = Modifier.size(20.dp), tint = colors.muted,
            )
            Spacer(Modifier.width(18.dp))
            Text(
                text = conversation.title.ifBlank { "新对话" },
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.bodyLarge,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (showTime) {
                Spacer(Modifier.width(12.dp))
                Text(
                    formatRelativeTimestamp(conversation.updatedAt),
                    style = MaterialTheme.typography.bodySmall, color = colors.muted, maxLines = 1,
                )
            }
        }
        StudioMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }, offset = DpOffset(48.dp, 0.dp)) {
            StudioMenuItem(
                if (conversation.isPinned) "取消置顶" else "置顶",
                { menuOpen = false; actions.togglePin(conversation.id, !conversation.isPinned) },
                icon = if (conversation.isPinned) StudioIcons.Unpin else StudioIcons.Pin,
            )
            StudioMenuItem("重命名", { menuOpen = false; edits.renaming = conversation }, icon = StudioIcons.Rename)
            StudioMenuItem("删除", { menuOpen = false; edits.deleting = conversation }, icon = StudioIcons.DeleteOutline, danger = true)
        }
    }
}

/** The rename and delete questions. Place it once next to the list. */
@Composable
fun ConversationDialogs(edits: ConversationEdits, actions: ConversationActions) {
    edits.renaming?.let { target ->
        var draft by remember(target.id) { mutableStateOf(target.title) }
        StudioDialog(
            title = "重命名对话",
            onDismissRequest = { edits.renaming = null },
            confirmText = "保存",
            confirmEnabled = draft.isNotBlank(),
            onConfirm = {
                actions.rename(target.id, draft.trim())
                edits.renaming = null
            },
        ) {
            DreaminaTextField(
                value = draft,
                onValueChange = { if (it.length <= 60) draft = it },
                label = "对话标题",
                placeholder = "输入新标题",
            )
        }
    }
    edits.deleting?.let { target ->
        StudioDialog(
            title = "删除对话？",
            text = "「${target.title.ifBlank { "新对话" }}」的记录删除后无法恢复，已提交的生成任务不受影响。",
            onDismissRequest = { edits.deleting = null },
            confirmText = "删除",
            danger = true,
            onConfirm = {
                actions.delete(target.id)
                edits.deleting = null
            },
        )
    }
}

/** Search over every saved conversation, opened from the drawer. */
@Composable
fun ConversationSearchPage(
    conversations: List<DirectorConversationSummary>,
    activeConversationId: String,
    isLoading: Boolean,
    actions: ConversationActions,
    onNewConversation: () -> Unit,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val focus = LocalFocusManager.current
    val edits = rememberConversationEdits()
    var query by rememberSaveable { mutableStateOf("") }
    val matches = remember(conversations, query) {
        val wanted = query.trim()
        if (wanted.isEmpty()) conversations else conversations.filter { it.title.contains(wanted, ignoreCase = true) }
    }
    Column(modifier.fillMaxSize().background(colors.bg).statusBarsPadding().imePadding()) {
        Row(
            Modifier.fillMaxWidth().padding(
                start = StudioMetrics.PageMargin, end = StudioMetrics.PageMargin,
                top = StudioMetrics.TopBarAbove, bottom = StudioMetrics.TopBarBelow,
            ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            StudioBackButton(onBack)
            Spacer(Modifier.width(8.dp))
            StudioSearchField(
                query = query, onQueryChange = { query = it }, modifier = Modifier.weight(1f),
                placeholder = "搜索对话", autoFocus = true, onSearch = { focus.clearFocus() },
            )
            Spacer(Modifier.width(8.dp))
            StudioRoundButton(
                StudioIcons.NewChat, "新建对话", onNewConversation, container = colors.ink, tint = colors.onInk,
            )
        }
        Box(Modifier.fillMaxSize().clip(StudioPanelShape).background(colors.surface)) {
            if (matches.isEmpty()) {
                Text(
                    text = when {
                        isLoading -> "正在读取对话…"
                        query.isBlank() -> "还没有对话"
                        else -> "没有找到「${query.trim()}」"
                    },
                    modifier = Modifier.align(Alignment.TopCenter).padding(top = 64.dp, start = 32.dp, end = 32.dp),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.muted,
                )
            } else {
                LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 6.dp, bottom = 32.dp)) {
                    conversationRows(matches, activeConversationId, edits, actions, showTime = true)
                }
            }
        }
    }
    ConversationDialogs(edits, actions)
}

internal fun formatRelativeTimestamp(epochSeconds: Double): String {
    if (epochSeconds <= 0.0) return ""
    val nowMs = System.currentTimeMillis()
    val targetMs = (epochSeconds * 1000.0).toLong()
    val diffMs = (nowMs - targetMs).coerceAtLeast(0L)
    val diffMinutes = diffMs / 60_000L
    val diffHours = diffMs / 3_600_000L

    return when {
        diffMinutes < 1L -> "刚刚"
        diffMinutes < 60L -> "$diffMinutes 分钟前"
        diffHours < 24L -> SimpleDateFormat("HH:mm", Locale.CHINA).format(Date(targetMs))
        else -> SimpleDateFormat("M月d日", Locale.CHINA).format(Date(targetMs))
    }
}
