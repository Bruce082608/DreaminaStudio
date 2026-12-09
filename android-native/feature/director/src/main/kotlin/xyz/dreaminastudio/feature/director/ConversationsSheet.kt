package xyz.dreaminastudio.feature.director

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AddComment
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.MovieCreation
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.DirectorContextUsage
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.core.model.StudioContextEstimator
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Shared drawer & sheet content displaying search, "+ 新建对话" pill CTA,
 * pinned conversations, and recent conversations with pin/rename/delete actions.
 */
@Composable
fun ConversationsDrawerContent(
    conversations: List<DirectorConversationSummary>,
    activeConversationId: String,
    isLoading: Boolean,
    onSelect: (String) -> Unit,
    onNewConversation: () -> Unit,
    onTogglePin: (String, Boolean) -> Unit,
    onRename: (String, String) -> Unit,
    onDelete: (String) -> Unit,
    modifier: Modifier = Modifier,
    listMaxHeight: Dp? = null,
    showHeader: Boolean = true,
    onAfterAction: (() -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    var searchQuery by remember { mutableStateOf("") }
    var renamingTarget by remember { mutableStateOf<DirectorConversationSummary?>(null) }
    var renameDraft by remember { mutableStateOf("") }
    var deletingTarget by remember { mutableStateOf<DirectorConversationSummary?>(null) }

    val filtered = remember(conversations, searchQuery) {
        val q = searchQuery.trim()
        if (q.isEmpty()) {
            conversations
        } else {
            conversations.filter { it.title.contains(q, ignoreCase = true) }
        }
    }
    val pinnedList = remember(filtered) { filtered.filter { it.isPinned } }
    val recentList = remember(filtered) { filtered.filterNot { it.isPinned } }

    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (showHeader) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Surface(
                    modifier = Modifier.size(34.dp),
                    shape = CircleShape,
                    color = colors.warmSoft,
                    border = BorderStroke(1.dp, colors.warmLine),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.MovieCreation,
                            contentDescription = null,
                            tint = colors.warmInk,
                            modifier = Modifier.size(17.dp),
                        )
                    }
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "导演会话",
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.ink,
                    )
                    Text(
                        text = "置顶的创作将固定在顶部",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
            }
        }

        // "+ 新建对话" pill CTA
        Surface(
            onClick = {
                onNewConversation()
                onAfterAction?.invoke()
            },
            modifier = Modifier
                .fillMaxWidth()
                .tactilePress(),
            shape = CircleShape,
            color = colors.ink,
            contentColor = colors.onInk,
            shadowElevation = if (colors.isDark) 0.dp else 4.dp,
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
            ) {
                Icon(
                    imageVector = Icons.Outlined.AddComment,
                    contentDescription = null,
                    modifier = Modifier.size(17.dp),
                )
                Spacer(modifier = Modifier.size(8.dp))
                Text(
                    text = "+ 新建对话",
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                )
            }
        }

        // Compact frosted search bar
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            color = colors.surfaceSubtle,
            border = BorderStroke(
                width = 1.dp,
                brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
            ),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Search,
                    contentDescription = null,
                    tint = colors.muted,
                    modifier = Modifier.size(17.dp),
                )
                Box(modifier = Modifier.weight(1f)) {
                    if (searchQuery.isEmpty()) {
                        Text(
                            text = "搜索历史对话…",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.faint,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    BasicTextField(
                        value = searchQuery,
                        onValueChange = { searchQuery = it },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        textStyle = MaterialTheme.typography.bodySmall.copy(color = colors.ink),
                        cursorBrush = SolidColor(colors.brand),
                    )
                }
                if (searchQuery.isNotEmpty()) {
                    Box(
                        modifier = Modifier
                            .size(22.dp)
                            .clip(CircleShape)
                            .background(colors.surfaceSoft)
                            .clickable { searchQuery = "" },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Close,
                            contentDescription = "清除搜索",
                            tint = colors.muted,
                            modifier = Modifier.size(13.dp),
                        )
                    }
                }
            }
        }

        when {
            isLoading && conversations.isEmpty() -> {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(160.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = colors.brand,
                        )
                        Text(
                            text = "正在读取历史对话…",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }
            }

            filtered.isEmpty() -> {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Outlined.Forum,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = if (searchQuery.isBlank()) "还没有历史对话" else "没有匹配的对话",
                    subtitle = if (searchQuery.isBlank()) {
                        "发出第一条消息后，对话会自动保存。"
                    } else {
                        "换个关键词试试，或直接开始一个新对话。"
                    },
                )
            }

            else -> {
                val resolvedListModifier = if (listMaxHeight != null) {
                    Modifier
                        .fillMaxWidth()
                        .heightIn(max = listMaxHeight)
                } else {
                    Modifier
                        .fillMaxWidth()
                        .weight(1f)
                }
                LazyColumn(
                    modifier = resolvedListModifier,
                    contentPadding = PaddingValues(bottom = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (pinnedList.isNotEmpty()) {
                        item(key = "section-pinned") {
                            ConversationSectionLabel(text = "已置顶 · ${pinnedList.size}")
                        }
                        items(pinnedList, key = { "pinned-${it.id}" }) { conversation ->
                            ConversationRowCard(
                                conversation = conversation,
                                isActive = conversation.id == activeConversationId,
                                onSelect = {
                                    onSelect(conversation.id)
                                    onAfterAction?.invoke()
                                },
                                onTogglePin = { onTogglePin(conversation.id, !conversation.isPinned) },
                                onStartRename = {
                                    renamingTarget = conversation
                                    renameDraft = conversation.title
                                },
                                onStartDelete = { deletingTarget = conversation },
                            )
                        }
                    }

                    if (recentList.isNotEmpty()) {
                        item(key = "section-recent") {
                            ConversationSectionLabel(
                                text = if (pinnedList.isNotEmpty()) "最近对话" else "全部对话",
                                modifier = Modifier.padding(top = if (pinnedList.isNotEmpty()) 6.dp else 0.dp),
                            )
                        }
                        items(recentList, key = { "recent-${it.id}" }) { conversation ->
                            ConversationRowCard(
                                conversation = conversation,
                                isActive = conversation.id == activeConversationId,
                                onSelect = {
                                    onSelect(conversation.id)
                                    onAfterAction?.invoke()
                                },
                                onTogglePin = { onTogglePin(conversation.id, !conversation.isPinned) },
                                onStartRename = {
                                    renamingTarget = conversation
                                    renameDraft = conversation.title
                                },
                                onStartDelete = { deletingTarget = conversation },
                            )
                        }
                    }
                }
            }
        }
    }

    if (renamingTarget != null) {
        val target = renamingTarget!!
        AlertDialog(
            onDismissRequest = { renamingTarget = null },
            containerColor = colors.surfaceElevated,
            title = {
                Text(
                    text = "重命名对话",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
            },
            text = {
                DreaminaTextField(
                    value = renameDraft,
                    onValueChange = { if (it.length <= 60) renameDraft = it },
                    label = "对话标题",
                    placeholder = "输入新标题",
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        val next = renameDraft.trim()
                        if (next.isNotEmpty()) {
                            onRename(target.id, next)
                        }
                        renamingTarget = null
                    },
                    enabled = renameDraft.trim().isNotEmpty(),
                ) {
                    Text("保存", color = colors.brandInk, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { renamingTarget = null }) {
                    Text("取消", color = colors.muted)
                }
            },
        )
    }

    if (deletingTarget != null) {
        val target = deletingTarget!!
        AlertDialog(
            onDismissRequest = { deletingTarget = null },
            containerColor = colors.surfaceElevated,
            title = {
                Text(
                    text = "删除对话？",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
            },
            text = {
                Text(
                    text = "确定删除「${target.title.ifBlank { "新对话" }}」吗？删除后对话记录无法恢复，已提交的生成任务仍会保留在任务页中。",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        onDelete(target.id)
                        deletingTarget = null
                    },
                ) {
                    Text("确认删除", color = colors.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { deletingTarget = null }) {
                    Text("取消", color = colors.muted)
                }
            },
        )
    }
}

@Composable
private fun ConversationSectionLabel(
    text: String,
    modifier: Modifier = Modifier,
) {
    Text(
        text = text,
        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
        color = DreaminaTheme.colors.muted,
        modifier = modifier.padding(horizontal = 4.dp, vertical = 2.dp),
    )
}

@Composable
private fun ConversationRowCard(
    conversation: DirectorConversationSummary,
    isActive: Boolean,
    onSelect: () -> Unit,
    onTogglePin: () -> Unit,
    onStartRename: () -> Unit,
    onStartDelete: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress()
            .clickable(onClick = onSelect),
        shape = RoundedCornerShape(14.dp),
        color = if (isActive) colors.brandSoft else colors.glassSurface,
        border = BorderStroke(
            width = 1.dp,
            brush = if (isActive) {
                Brush.verticalGradient(listOf(colors.brandLine, colors.brand.copy(alpha = 0.35f)))
            } else {
                Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder))
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(start = 12.dp, end = 4.dp, top = 10.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    if (conversation.isPinned) {
                        Icon(
                            imageVector = Icons.Rounded.Star,
                            contentDescription = "已置顶",
                            tint = colors.warm,
                            modifier = Modifier.size(13.dp),
                        )
                    }
                    Text(
                        text = conversation.title.ifBlank { "新对话" },
                        style = MaterialTheme.typography.titleSmall.copy(
                            fontWeight = if (isActive) FontWeight.SemiBold else FontWeight.Medium,
                        ),
                        color = if (isActive) colors.brandInk else colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Spacer(modifier = Modifier.height(3.dp))
                val timeLabel = formatRelativeTimestamp(conversation.updatedAt)
                val meta = buildList {
                    if (conversation.messageCount > 0) add("${conversation.messageCount} 条")
                    if (timeLabel.isNotBlank()) add(timeLabel)
                }.joinToString(" · ")
                if (meta.isNotBlank()) {
                    Text(
                        text = meta,
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                        maxLines = 1,
                    )
                }
            }

            IconButton(
                onClick = onTogglePin,
                modifier = Modifier.size(30.dp),
            ) {
                Icon(
                    imageVector = if (conversation.isPinned) Icons.Rounded.Star else Icons.Outlined.StarOutline,
                    contentDescription = if (conversation.isPinned) "取消置顶" else "置顶对话",
                    tint = if (conversation.isPinned) colors.warm else colors.muted,
                    modifier = Modifier.size(16.dp),
                )
            }

            IconButton(
                onClick = onStartRename,
                modifier = Modifier.size(30.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.Edit,
                    contentDescription = "重命名",
                    tint = colors.muted,
                    modifier = Modifier.size(16.dp),
                )
            }

            IconButton(
                onClick = onStartDelete,
                modifier = Modifier.size(30.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.DeleteOutline,
                    contentDescription = "删除对话",
                    tint = colors.danger,
                    modifier = Modifier.size(16.dp),
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConversationsBottomSheet(
    conversations: List<DirectorConversationSummary>,
    activeConversationId: String,
    isLoading: Boolean,
    onSelect: (String) -> Unit,
    onNewConversation: () -> Unit,
    onTogglePin: (String, Boolean) -> Unit,
    onRename: (String, String) -> Unit,
    onDelete: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "历史对话",
        subtitle = "选择一个对话继续，置顶的会话将固定在顶部",
    ) {
        ConversationsDrawerContent(
            conversations = conversations,
            activeConversationId = activeConversationId,
            isLoading = isLoading,
            onSelect = onSelect,
            onNewConversation = onNewConversation,
            onTogglePin = onTogglePin,
            onRename = onRename,
            onDelete = onDelete,
            modifier = Modifier.fillMaxWidth(),
            listMaxHeight = 380.dp,
            showHeader = false,
            onAfterAction = onDismiss,
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ContextBudgetSheet(
    contextUsage: DirectorContextUsage?,
    draftInput: String,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val computed = remember(contextUsage, draftInput) {
        StudioContextEstimator.computeComposerContext(contextUsage, draftInput)
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "上下文窗口占用",
        subtitle = "实时估算当前对话记忆长度，包含草稿预估占用",
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            if (computed == null) {
                ActionInfoNote(
                    text = "新对话尚未产生服务端上下文统计，发送消息后将自动显示精确占用。",
                    tone = BadgeTone.Neutral,
                )
            } else {
                val pct = computed.percent.coerceIn(0.0, 100.0)
                val fraction = (pct / 100.0).toFloat()
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "${StudioContextEstimator.formatCompactTokens(computed.used)} / ${StudioContextEstimator.formatCompactTokens(computed.max)} tokens",
                                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = colors.ink,
                            )
                            DreaminaStatusBadge(
                                text = if (computed.calibrated) {
                                    "已校准 (${computed.samples} 次)"
                                } else {
                                    "本地估算"
                                },
                                tone = if (computed.calibrated) BadgeTone.Success else BadgeTone.Neutral,
                            )
                        }

                        DreaminaLiveProgressBar(
                            progress = fraction,
                            active = false,
                            height = 8.dp,
                        )

                        Text(
                            text = "当前占用 ${String.format(Locale.US, "%.1f", pct)}%",
                            style = MaterialTheme.typography.labelSmall,
                            color = if (pct >= 90.0) colors.warmInk else colors.muted,
                        )
                    }
                }

                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = colors.surfaceElevated,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Column(modifier = Modifier.padding(14.dp)) {
                        BudgetDetailRow(
                            label = "模型窗口上限",
                            value = "${StudioContextEstimator.formatCompactTokens(computed.window)} tokens",
                        )
                        HorizontalDivider(
                            modifier = Modifier.padding(vertical = 8.dp),
                            color = colors.lineSoft,
                        )
                        BudgetDetailRow(
                            label = "预留回复预算",
                            value = "${StudioContextEstimator.formatCompactTokens(computed.reserved)} tokens",
                        )
                        HorizontalDivider(
                            modifier = Modifier.padding(vertical = 8.dp),
                            color = colors.lineSoft,
                        )
                        BudgetDetailRow(
                            label = "已省略较早轮次",
                            value = if (computed.omittedTurns > 0) "${computed.omittedTurns} 轮" else "无省略",
                            highlight = computed.omittedTurns > 0,
                        )
                    }
                }

                Text(
                    text = if (computed.omittedTurns > 0) {
                        "为了保证响应稳定性与速度，较早的 ${computed.omittedTurns} 轮对话已自动从模型上下文中省略；所有分镜方案与结果仍完整保留在当前会话中。"
                    } else {
                        "预留预算用于确保 AI 导演有充足空间输出完整分镜规划与提示词。"
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.muted,
                )
            }
        }
    }
}

@Composable
private fun BudgetDetailRow(
    label: String,
    value: String,
    highlight: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
        )
        Text(
            text = value,
            style = MaterialTheme.typography.bodySmall.copy(
                fontWeight = FontWeight.SemiBold,
                fontFeatureSettings = "tnum",
            ),
            color = if (highlight) colors.warmInk else colors.ink,
        )
    }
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
