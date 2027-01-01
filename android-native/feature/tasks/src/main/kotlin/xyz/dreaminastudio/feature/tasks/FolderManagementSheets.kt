package xyz.dreaminastudio.feature.tasks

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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalSheetClose
import xyz.dreaminastudio.core.designsystem.StudioCardRow
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.quietClick
import xyz.dreaminastudio.core.designsystem.sheetBleed
import xyz.dreaminastudio.core.designsystem.sheetBottom
import xyz.dreaminastudio.core.designsystem.sheetScroll
import xyz.dreaminastudio.core.designsystem.studioRowShape
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.HistoryGroup
import xyz.dreaminastudio.core.model.OutputFolder

/** One folder or director group: thin icon, name, and how much is in it. Press and hold for its menu. */
@Composable
fun HistoryGroupRow(
    group: HistoryGroup,
    onOpen: () -> Unit,
    onRename: () -> Unit,
    onDeleteFolder: () -> Unit,
    modifier: Modifier = Modifier,
    onOpenDirectorConversation: ((String) -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    var menuOpen by remember { mutableStateOf(false) }
    val isDirector = group.kind == "director"
    val itemCount = maxOf(group.shotCount, group.counts.all, group.runs.size, group.covers.size)
    val conversation = group.conversationId?.takeIf { isDirector && it.isNotBlank() && onOpenDirectorConversation != null }
    val hasMenu = !group.system || conversation != null
    Box(modifier) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = StudioMetrics.ListRow)
                .clip(MaterialTheme.shapes.medium)
                .quietClick(onOpen, if (hasMenu) ({ menuOpen = true }) else null)
                .padding(start = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                if (isDirector) StudioIcons.Chat else StudioIcons.Folder,
                contentDescription = null, modifier = Modifier.size(20.dp), tint = colors.muted,
            )
            Spacer(Modifier.width(18.dp))
            Text(
                text = group.title.ifBlank { if (isDirector) "AI 导演作品" else "未命名文件夹" },
                modifier = Modifier.weight(1f),
                style = MaterialTheme.typography.bodyLarge,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.width(12.dp))
            Text(
                text = listOfNotNull(
                    "$itemCount 件",
                    if (group.counts.failed > 0) "${group.counts.failed} 件失败" else null,
                    TasksFormatters.formatRelativeTime(group.time).ifBlank { null },
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
                maxLines = 1,
            )
            if (hasMenu) {
                Box(
                    Modifier.size(40.dp).clip(CircleShape).clickable { menuOpen = true }.semantics { contentDescription = "分组操作" },
                    contentAlignment = Alignment.Center,
                ) { Icon(StudioIcons.MoreHoriz, contentDescription = null, modifier = Modifier.size(18.dp), tint = colors.muted) }
            } else {
                Spacer(Modifier.width(40.dp))
            }
        }
        Box(Modifier.align(Alignment.BottomEnd)) {
            StudioMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                if (conversation != null) {
                    StudioMenuItem(
                        "打开原对话", { menuOpen = false; onOpenDirectorConversation?.invoke(conversation) }, icon = StudioIcons.Chat,
                    )
                }
                if (!group.system) {
                    StudioMenuItem("重命名", { menuOpen = false; onRename() }, icon = StudioIcons.Rename)
                    if (group.kind == "folder") {
                        StudioMenuItem("删除文件夹", { menuOpen = false; onDeleteFolder() }, icon = StudioIcons.DeleteOutline, danger = true)
                    }
                }
            }
        }
    }
}

@Composable
fun CreateFolderSheet(
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) = FolderNameDialog("新建文件夹", "", "例如：海边短片", "创建", onConfirm, onDismiss)

@Composable
fun RenameGroupSheet(
    initialName: String,
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) = FolderNameDialog("重命名分组", initialName, "", "保存", onConfirm, onDismiss)

@Composable
private fun FolderNameDialog(
    title: String,
    initialName: String,
    placeholder: String,
    confirmText: String,
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var name by remember(initialName) { mutableStateOf(initialName) }
    StudioDialog(
        title = title,
        onDismissRequest = onDismiss,
        confirmText = confirmText,
        confirmEnabled = name.isNotBlank(),
        onConfirm = {
            onConfirm(name.trim())
            onDismiss()
        },
    ) {
        DreaminaTextField(value = name, onValueChange = { name = it }, label = "名称", placeholder = placeholder)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MoveToFolderSheet(
    folders: List<OutputFolder>,
    unfiledKey: String,
    currentFolderKey: String?,
    onSelectFolder: (String) -> Unit,
    onRequestCreateFolder: () -> Unit,
    onDismiss: () -> Unit,
) {
    // The server lists 未归档 as a system folder too; it already has its own first row.
    val others = remember(folders, unfiledKey) { folders.filter { it.key != unfiledKey } }
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "移动到文件夹") {
        val close = LocalSheetClose.current
        val choose: (String) -> Unit = { key ->
            onSelectFolder(key)
            close()
        }
        StudioGroup {
            row("新建文件夹", icon = StudioIcons.CreateNewFolder) {
                close()
                onRequestCreateFolder()
            }
        }
        Spacer(Modifier.height(12.dp))
        LazyColumn(
            modifier = Modifier.fillMaxWidth().sheetBleed(420.dp)
                .clip(RoundedCornerShape(topStart = StudioMetrics.CardCorner, topEnd = StudioMetrics.CardCorner)),
            contentPadding = PaddingValues(bottom = sheetBottom),
            verticalArrangement = Arrangement.spacedBy(StudioMetrics.CardGap),
        ) {
            item(key = unfiledKey) {
                StudioCardRow(
                    title = "未归档",
                    shape = studioRowShape(0, others.size + 1),
                    selected = currentFolderKey.isNullOrBlank() || currentFolderKey == unfiledKey,
                    onClick = { choose(unfiledKey) },
                )
            }
            itemsIndexed(others, key = { _, folder -> folder.key }) { index, folder ->
                StudioCardRow(
                    title = folder.name,
                    shape = studioRowShape(index + 1, others.size + 1),
                    value = "${folder.runCount} 件",
                    selected = currentFolderKey == folder.key,
                    onClick = { choose(folder.key) },
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RunParamsDetailSheet(
    run: AgentRun,
    contract: CreationContract,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "任务详情") {
        Column(
            modifier = Modifier.fillMaxWidth().sheetScroll(680.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            run.displayError?.let { message -> StudioNote(message, tone = BadgeTone.Danger) }
            if (run.idea.isNotBlank()) {
                StudioGroup {
                    item {
                        Column(Modifier.padding(start = 13.dp, top = 4.dp, end = 4.dp, bottom = 14.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(
                                    "提示词", modifier = Modifier.weight(1f),
                                    style = MaterialTheme.typography.bodySmall, color = colors.muted,
                                )
                                Box(
                                    Modifier.size(40.dp).clip(CircleShape).clickable {
                                        clipboard.setText(AnnotatedString(run.idea))
                                        copied = true
                                    }.semantics { contentDescription = if (copied) "已复制" else "复制提示词" },
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        if (copied) StudioIcons.Check else StudioIcons.ContentCopy, contentDescription = null,
                                        modifier = Modifier.size(17.dp), tint = colors.muted,
                                    )
                                }
                            }
                            Text(
                                run.idea, modifier = Modifier.padding(end = 9.dp),
                                style = MaterialTheme.typography.bodyMedium, color = colors.ink,
                            )
                        }
                    }
                }
            }
            val cost = if (run.creditCost > 0) run.creditCost else run.estimatedCreditCost
            StudioGroup {
                row("状态", value = TasksFormatters.stageLabel(run))
                row("类型", value = CreationEngine.taskLabel(run.taskType))
                row("模型", value = CreationEngine.modelDisplayName(contract, run.taskType, run.jimengModel))
                if (run.ratio.isNotBlank()) row("画幅", value = run.ratio)
                if (run.width != null && run.height != null) row("尺寸", value = "${run.width} × ${run.height}")
                if (run.resolution.isNotBlank()) row("清晰度", value = run.resolution)
                if (run.duration > 0) row("时长", value = "${run.duration} 秒")
                if (run.style.isNotBlank()) row("风格", value = run.style)
                if (cost > 0) row("积分", value = "$cost")
                row("创建时间", value = TasksFormatters.formatFullTime(run.createdAt))
            }
            SelectionContainer {
                Text(
                    "任务编号 ${run.id}", modifier = Modifier.padding(horizontal = 13.dp),
                    style = MaterialTheme.typography.bodySmall, color = colors.muted,
                )
            }
        }
    }
}
