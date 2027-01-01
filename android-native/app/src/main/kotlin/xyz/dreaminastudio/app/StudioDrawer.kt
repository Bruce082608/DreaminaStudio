package xyz.dreaminastudio.app

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioListRow
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioWordmark
import xyz.dreaminastudio.core.designsystem.studioFadeOut
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.feature.director.ConversationActions
import xyz.dreaminastudio.feature.director.ConversationDialogs
import xyz.dreaminastudio.feature.director.conversationRows
import xyz.dreaminastudio.feature.director.rememberConversationEdits

/** The side menu: credits, 找灵感, saved conversations, and settings, search and new chat at the foot. */
@Composable
internal fun StudioDrawerContent(
    credits: String,
    unreadCount: Int,
    conversations: List<DirectorConversationSummary>,
    activeConversationId: String,
    isLoading: Boolean,
    actions: ConversationActions,
    onNewConversation: () -> Unit,
    onOpenCredits: () -> Unit,
    onOpenNotifications: () -> Unit,
    onOpenInspiration: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenSearch: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val edits = rememberConversationEdits()
    Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
        Row(
            Modifier.fillMaxWidth().padding(start = 24.dp, end = 16.dp, top = StudioMetrics.TopBarAbove).height(44.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            StudioWordmark(Modifier.weight(1f))
            StudioRoundButton(
                StudioIcons.Notifications, if (unreadCount > 0) "通知，$unreadCount 条未读" else "通知", onOpenNotifications,
                dot = unreadCount > 0, container = colors.control,
            )
        }
        LazyColumn(
            Modifier.weight(1f).fillMaxWidth().studioFadeOut(clear = 0.dp, fade = 16.dp),
            contentPadding = PaddingValues(top = 16.dp, bottom = 18.dp),
        ) {
            item(key = "credits") {
                Row(
                    Modifier
                        .padding(horizontal = 16.dp)
                        .fillMaxWidth()
                        .height(56.dp)
                        .clip(MaterialTheme.shapes.medium)
                        .background(colors.drawerCard)
                        .clickable(role = Role.Button, onClick = onOpenCredits)
                        .padding(start = 12.dp, end = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(StudioIcons.Toll, contentDescription = null, modifier = Modifier.size(20.dp), tint = colors.muted)
                    Spacer(Modifier.width(17.dp))
                    Text("积分", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge, color = colors.ink)
                    Text(credits, style = MaterialTheme.typography.bodyMedium, color = colors.muted)
                    Spacer(Modifier.width(4.dp))
                    Icon(StudioIcons.ChevronRight, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted)
                }
            }
            item(key = "inspiration") {
                StudioListRow("找灵感", onOpenInspiration, Modifier.padding(top = 8.dp), icon = StudioIcons.Lightbulb)
            }
            if (conversations.isEmpty()) {
                item(key = "empty") {
                    Text(
                        if (isLoading) "正在读取对话…" else "和 AI 导演的对话会列在这里。",
                        modifier = Modifier.padding(horizontal = StudioMetrics.ListInset, vertical = 20.dp),
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.muted,
                    )
                }
            } else {
                conversationRows(conversations, activeConversationId, edits, actions)
            }
        }
        Row(
            Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            StudioRoundButton(StudioIcons.Settings, "设置", onOpenSettings)
            Row(
                Modifier
                    .weight(1f)
                    .height(44.dp)
                    .clip(CircleShape)
                    .background(colors.control)
                    .clickable(role = Role.Button, onClick = onOpenSearch)
                    .semantics { contentDescription = "搜索对话" }
                    .padding(start = 15.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(StudioIcons.Search, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted)
                Spacer(Modifier.width(8.dp))
                Text("搜索", style = MaterialTheme.typography.bodyLarge, color = colors.muted)
            }
            StudioRoundButton(StudioIcons.NewChat, "新建对话", onNewConversation, container = colors.ink, tint = colors.onInk)
        }
    }
    ConversationDialogs(edits, actions)
}
