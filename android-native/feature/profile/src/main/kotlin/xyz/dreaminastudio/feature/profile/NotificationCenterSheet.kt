package xyz.dreaminastudio.feature.profile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioDot
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioTap
import xyz.dreaminastudio.core.designsystem.sheetBleed
import xyz.dreaminastudio.core.designsystem.sheetBottom
import xyz.dreaminastudio.core.designsystem.studioItem
import xyz.dreaminastudio.core.designsystem.studioRowShape
import xyz.dreaminastudio.core.model.NotificationRecord

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NotificationCenterSheet(
    notifications: List<NotificationRecord>,
    unreadCount: Int,
    isMarkingAll: Boolean,
    onMarkRead: (String) -> Unit,
    onMarkAllRead: () -> Unit,
    onNavigateAction: (actionPath: String?, entityId: String?) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "通知",
        action = if (unreadCount > 0 || isMarkingAll) {
            {
                Text(
                    text = if (isMarkingAll) "处理中…" else "全部已读",
                    modifier = Modifier.clip(CircleShape)
                        .clickable(enabled = unreadCount > 0 && !isMarkingAll, onClick = onMarkAllRead)
                        .padding(horizontal = 8.dp, vertical = 10.dp),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.brandInk,
                )
            }
        } else {
            null
        },
    ) {
        if (notifications.isEmpty()) {
            DreaminaEmptyState(
                icon = { Icon(StudioIcons.Notifications, null, Modifier.size(24.dp)) },
                title = "暂无通知",
                subtitle = "任务提醒、积分变动和系统公告会显示在这里。",
            )
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxWidth().sheetBleed(620.dp),
                contentPadding = PaddingValues(bottom = sheetBottom),
                verticalArrangement = Arrangement.spacedBy(StudioMetrics.CardGap),
            ) {
                itemsIndexed(notifications, key = { _, record -> record.id }) { index, record ->
                    NotificationRow(
                        record = record,
                        shape = studioRowShape(index, notifications.size),
                        modifier = studioItem(),
                        onClick = {
                            if (record.readAt == null) {
                                onMarkRead(record.id)
                            }
                            if (!record.actionPath.isNullOrBlank()) {
                                onDismiss()
                                onNavigateAction(record.actionPath, record.entityId)
                            }
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun NotificationRow(record: NotificationRecord, shape: Shape, modifier: Modifier, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    val isUnread = record.readAt == null
    val problem = record.severity.trim().lowercase(Locale.US) in setOf("error", "danger", "failed")
    val hasAction = !record.actionPath.isNullOrBlank()
    StudioTap(
        onClick = onClick, enabled = isUnread || hasAction, modifier = modifier.fillMaxWidth(), shape = shape, color = colors.card, give = 1f,
    ) {
        Row(Modifier.padding(start = 12.6.dp, end = 15.dp, top = 12.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = record.title.ifBlank { "系统通知" },
                        modifier = Modifier.weight(1f, fill = false),
                        style = MaterialTheme.typography.bodyLarge.copy(fontWeight = if (isUnread) FontWeight.Medium else FontWeight.Normal),
                        color = if (problem) colors.dangerInk else colors.ink,
                    )
                    AnimatedVisibility(isUnread, enter = DreaminaTheme.motion.pop, exit = DreaminaTheme.motion.unpop) {
                        StudioDot(Modifier.padding(start = 7.dp))
                    }
                }
                if (record.message.isNotBlank()) {
                    Text(record.message, style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
                Text(
                    ProfileFormatters.formatRelativeTime(record.createdAt),
                    style = MaterialTheme.typography.bodySmall, color = colors.faint,
                )
            }
            if (hasAction) {
                Spacer(Modifier.width(12.dp))
                Text(
                    record.actionLabel?.takeIf { it.isNotBlank() } ?: "查看",
                    style = MaterialTheme.typography.bodySmall, color = colors.muted,
                )
                Box(Modifier.padding(start = 4.dp)) {
                    Icon(StudioIcons.ChevronRight, null, Modifier.size(18.dp), tint = colors.muted)
                }
            }
        }
    }
}
