package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.NotificationRecord
import java.util.Locale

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
        title = "通知中心",
    ) {
        if (unreadCount > 0 || isMarkingAll) {
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "$unreadCount 条未读",
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.muted,
                )
                TextButton(onClick = onMarkAllRead, enabled = unreadCount > 0 && !isMarkingAll) {
                    Text(if (isMarkingAll) "处理中…" else "全部标为已读", color = colors.brandInk)
                }
            }
        } else if (notifications.isNotEmpty()) {
            Text("全部已读", style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }

        if (notifications.isEmpty()) {
            DreaminaEmptyState(
                icon = { Icon(Icons.Outlined.NotificationsNone, null, Modifier.size(26.dp)) },
                title = "暂无通知",
                subtitle = "任务提醒、积分变动和系统公告会显示在这里。",
            )
        } else {
            LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 480.dp)) {
                itemsIndexed(notifications) { index, record ->
                    if (index > 0) HorizontalDivider(color = colors.lineSoft)
                    NotificationRow(
                        record = record,
                        onClick = {
                            if (record.readAt == null) {
                                onMarkRead(record.id)
                            }
                            if (!record.actionPath.isNullOrBlank()) {
                                onNavigateAction(record.actionPath, record.entityId)
                                onDismiss()
                            }
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun NotificationRow(
    record: NotificationRecord,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val isUnread = record.readAt == null

    val (icon, tint) = when (record.severity.trim().lowercase(Locale.US)) {
        "error", "danger", "failed" -> Icons.Outlined.ErrorOutline to colors.dangerInk
        "warning", "warn" -> Icons.Outlined.WarningAmber to colors.warmInk
        "success", "completed" -> Icons.Outlined.CheckCircle to colors.success
        else -> Icons.Outlined.Notifications to colors.muted
    }
    val hasAction = !record.actionPath.isNullOrBlank()
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .then(if (isUnread || hasAction) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
            .padding(vertical = 14.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(icon, null, Modifier.size(20.dp), tint = tint)
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                text = record.title.ifBlank { "系统通知" },
                style = MaterialTheme.typography.titleSmall,
                fontWeight = if (isUnread) FontWeight.SemiBold else FontWeight.Normal,
                color = colors.ink,
            )
            if (record.message.isNotBlank()) {
                Text(record.message, style = MaterialTheme.typography.bodySmall, color = colors.muted)
            }
            Text(
                text = (if (isUnread) "未读 · " else "") + ProfileFormatters.formatRelativeTime(record.createdAt),
                style = MaterialTheme.typography.labelSmall,
                color = if (isUnread) colors.brandInk else colors.muted,
            )
            if (hasAction) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = record.actionLabel?.takeIf { it.isNotBlank() } ?: "查看详情",
                        modifier = Modifier.weight(1f, fill = false),
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.brandInk,
                    )
                    Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, Modifier.size(14.dp), tint = colors.brandInk)
                }
            }
        }
    }
}
