package xyz.dreaminastudio.feature.profile

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DoneAll
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.NotificationsNone
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaCard
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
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
        subtitle = "创作任务提醒、余额预警与系统公告",
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            DreaminaStatusBadge(
                text = if (unreadCount > 0) "未读 $unreadCount 条" else "全部已读",
                tone = if (unreadCount > 0) BadgeTone.Brand else BadgeTone.Neutral,
            )

            DreaminaSecondaryButton(
                text = if (isMarkingAll) "处理中…" else "全部已读",
                onClick = onMarkAllRead,
                enabled = unreadCount > 0 && !isMarkingAll,
                loading = isMarkingAll,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.DoneAll,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                },
            )
        }

        Spacer(modifier = Modifier.height(12.dp))

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 480.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (notifications.isEmpty()) {
                DreaminaCard(
                    modifier = Modifier.fillMaxWidth(),
                    containerColor = colors.surfaceSubtle,
                    borderColor = colors.lineSoft,
                ) {
                    DreaminaEmptyState(
                        icon = {
                            Icon(
                                imageVector = Icons.Outlined.NotificationsNone,
                                contentDescription = null,
                                modifier = Modifier.size(26.dp),
                            )
                        },
                        title = "暂无通知",
                        subtitle = "当生成任务完成、失败或积分余额变动时，会第一时间在此通知您",
                    )
                }
            } else {
                notifications.forEach { record ->
                    NotificationItemCard(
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
private fun NotificationItemCard(
    record: NotificationRecord,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val isUnread = record.readAt == null

    val (icon, iconTint, iconBg) = when (record.severity.trim().lowercase(Locale.US)) {
        "error", "danger", "failed" -> Triple(
            Icons.Outlined.ErrorOutline,
            colors.dangerInk,
            colors.dangerSoft,
        )
        "warning", "warn" -> Triple(
            Icons.Outlined.WarningAmber,
            colors.warmInk,
            colors.warmSoft,
        )
        "success", "completed" -> Triple(
            Icons.Outlined.CheckCircle,
            colors.success,
            colors.successSoft,
        )
        else -> Triple(
            Icons.Outlined.Notifications,
            colors.brandInk,
            colors.brandSoft,
        )
    }

    Surface(
        onClick = onClick,
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = if (isUnread) colors.surface else colors.surfaceSubtle,
        border = BorderStroke(
            width = 1.dp,
            color = if (isUnread) colors.brandLine else colors.lineSoft,
        ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(14.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .background(iconBg, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = iconTint,
                )
            }

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        if (isUnread) {
                            Box(
                                modifier = Modifier
                                    .size(8.dp)
                                    .background(colors.brand, CircleShape),
                            )
                        }
                        Text(
                            text = record.title.ifBlank { "系统通知" },
                            style = MaterialTheme.typography.titleSmall.copy(
                                fontWeight = if (isUnread) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }

                    Text(
                        text = ProfileFormatters.formatRelativeTime(record.createdAt),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                    )
                }

                if (record.message.isNotBlank()) {
                    Text(
                        text = record.message,
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.muted,
                    )
                }

                if (!record.actionPath.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(2.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Text(
                            text = record.actionLabel?.takeIf { it.isNotBlank() } ?: "查看详情",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = colors.brandInk,
                        )
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.ArrowForward,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = colors.brandInk,
                        )
                    }
                }
            }
        }
    }
}
