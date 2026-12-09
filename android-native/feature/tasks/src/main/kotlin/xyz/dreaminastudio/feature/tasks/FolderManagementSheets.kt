package xyz.dreaminastudio.feature.tasks

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.CreateNewFolder
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.DriveFileRenameOutline
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.HistoryGroup
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.ServerConfig

@Composable
fun HistoryGroupCard(
    group: HistoryGroup,
    serverConfig: ServerConfig,
    onOpen: () -> Unit,
    onRename: () -> Unit,
    onDeleteFolder: () -> Unit,
    modifier: Modifier = Modifier,
    onOpenDirectorConversation: ((String) -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    var menuExpanded by remember { mutableStateOf(false) }

    val coverUrls = remember(group.id, group.covers, group.runs, serverConfig) {
        val sources = (group.covers + group.runs).distinctBy { it.id }
        sources.mapNotNull { TasksFormatters.resolvePreviewUrl(it, serverConfig) }.take(4)
    }

    val isDirector = group.kind == "director"
    val itemCount = maxOf(group.shotCount, group.counts.all, group.runs.size, group.covers.size)
    val cardShape = RoundedCornerShape(20.dp)

    DreaminaGlassCard(
        modifier = modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (colors.isDark) 8.dp else 4.dp,
                shape = cardShape,
                ambientColor = Color.Black.copy(alpha = if (colors.isDark) 0.30f else 0.06f),
                spotColor = colors.brand.copy(alpha = 0.12f),
                clip = false,
            ),
        shape = cardShape,
        onClick = onOpen,
        contentPadding = PaddingValues(13.dp),
        containerColor = colors.glassSurfaceStrong,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // 2x2 collage thumbnail cover
            GroupCollageCover(
                urls = coverUrls,
                isDirector = isDirector,
                itemCount = itemCount,
                modifier = Modifier.size(88.dp),
            )

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    DreaminaStatusBadge(
                        text = when {
                            isDirector -> "AI 导演"
                            group.system -> "系统分组"
                            else -> "文件夹"
                        },
                        tone = when {
                            isDirector -> BadgeTone.Warm
                            group.system -> BadgeTone.Neutral
                            else -> BadgeTone.Brand
                        },
                    )
                    if (group.time > 0.0) {
                        Text(
                            text = TasksFormatters.formatRelativeTime(group.time),
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.faint,
                            maxLines = 1,
                        )
                    }
                }

                Text(
                    text = group.title.ifBlank { if (isDirector) "AI 导演作品集" else "未命名文件夹" },
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    DreaminaStatusBadge(
                        text = "$itemCount 件作品",
                        tone = BadgeTone.Neutral,
                    )
                    if (group.counts.failed > 0) {
                        DreaminaStatusBadge(
                            text = "${group.counts.failed} 失败",
                            tone = BadgeTone.Danger,
                        )
                    }
                }

                val convId = group.conversationId
                if (isDirector && !convId.isNullOrBlank() && onOpenDirectorConversation != null) {
                    OpenDirectorConversationChip(
                        onClick = { onOpenDirectorConversation(convId) },
                    )
                }
            }

            if (!group.system) {
                Box {
                    IconButton(onClick = { menuExpanded = true }) {
                        Icon(
                            imageVector = Icons.Rounded.MoreVert,
                            contentDescription = "分组操作",
                            tint = colors.muted,
                        )
                    }
                    DropdownMenu(
                        expanded = menuExpanded,
                        onDismissRequest = { menuExpanded = false },
                        containerColor = colors.surfaceOpaque,
                    ) {
                        DropdownMenuItem(
                            text = { Text("重命名") },
                            leadingIcon = {
                                Icon(Icons.Outlined.DriveFileRenameOutline, contentDescription = null)
                            },
                            onClick = {
                                menuExpanded = false
                                onRename()
                            },
                        )
                        if (group.kind == "folder") {
                            DropdownMenuItem(
                                text = { Text("删除文件夹", color = colors.dangerInk) },
                                leadingIcon = {
                                    Icon(
                                        Icons.Outlined.DeleteOutline,
                                        contentDescription = null,
                                        tint = colors.dangerInk,
                                    )
                                },
                                onClick = {
                                    menuExpanded = false
                                    onDeleteFolder()
                                },
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun GroupCollageCover(
    urls: List<String>,
    isDirector: Boolean,
    itemCount: Int,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val coverShape = RoundedCornerShape(14.dp)

    Surface(
        modifier = modifier,
        shape = coverShape,
        color = colors.surfaceSubtle,
        border = BorderStroke(
            width = 0.8.dp,
            brush = Brush.verticalGradient(listOf(colors.glassHighlight, colors.glassBorder)),
        ),
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            if (urls.isEmpty()) {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = if (isDirector) Icons.Outlined.MovieCreation else Icons.Outlined.FolderOpen,
                        contentDescription = null,
                        modifier = Modifier.size(28.dp),
                        tint = colors.faint,
                    )
                }
            } else if (urls.size == 1) {
                AsyncImage(
                    model = ImageRequest.Builder(context)
                        .data(urls[0])
                        .crossfade(true)
                        .build(),
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(colors.bg.copy(alpha = 0.7f))
                        .padding(2.dp),
                    verticalArrangement = Arrangement.spacedBy(2.5.dp),
                ) {
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp),
                    ) {
                        CollageCell(
                            url = urls.getOrNull(0),
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(4.dp)),
                        )
                        CollageCell(
                            url = urls.getOrNull(1),
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(4.dp)),
                        )
                    }
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(2.5.dp),
                    ) {
                        CollageCell(
                            url = urls.getOrNull(2),
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(4.dp)),
                        )
                        CollageCell(
                            url = urls.getOrNull(3),
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(4.dp)),
                        )
                    }
                }
            }

            if (itemCount > 0) {
                Surface(
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(4.dp),
                    shape = CircleShape,
                    color = Color(0xA6141418),
                    border = BorderStroke(0.6.dp, Color.White.copy(alpha = 0.24f)),
                ) {
                    Text(
                        text = "$itemCount",
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.5.dp),
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = Color.White,
                    )
                }
            }
        }
    }
}

@Composable
private fun CollageCell(
    url: String?,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    Box(
        modifier = modifier.background(colors.surfaceSoft),
    ) {
        if (url != null) {
            AsyncImage(
                model = ImageRequest.Builder(context)
                    .data(url)
                    .crossfade(true)
                    .build(),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun OpenedGroupHeaderBar(
    title: String,
    kind: String,
    totalCount: Int,
    isSystem: Boolean,
    onBack: () -> Unit,
    onRename: () -> Unit,
    onDeleteFolder: () -> Unit,
    modifier: Modifier = Modifier,
    conversationId: String? = null,
    onOpenDirectorConversation: ((String) -> Unit)? = null,
) {
    val colors = DreaminaTheme.colors
    DreaminaGlassCard(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                onClick = onBack,
                modifier = Modifier
                    .size(36.dp)
                    .tactilePress(),
                shape = CircleShape,
                color = colors.surfaceSubtle,
                border = BorderStroke(1.dp, colors.line),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                        contentDescription = "返回分组列表",
                        modifier = Modifier.size(18.dp),
                        tint = colors.ink,
                    )
                }
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title.ifBlank { "分组详情" },
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = "${if (kind == "director") "AI 导演" else "文件夹"} · $totalCount 个作品",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
            }

            if (kind == "director" && !conversationId.isNullOrBlank() && onOpenDirectorConversation != null) {
                OpenDirectorConversationChip(
                    onClick = { onOpenDirectorConversation(conversationId) },
                )
            }

            if (!isSystem) {
                IconButton(onClick = onRename) {
                    Icon(
                        imageVector = Icons.Outlined.DriveFileRenameOutline,
                        contentDescription = "重命名",
                        tint = colors.muted,
                    )
                }
                if (kind == "folder") {
                    IconButton(onClick = onDeleteFolder) {
                        Icon(
                            imageVector = Icons.Outlined.DeleteOutline,
                            contentDescription = "删除文件夹",
                            tint = colors.dangerInk,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun OpenDirectorConversationChip(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = modifier.tactilePress(),
        shape = CircleShape,
        color = colors.brandSoft,
        border = BorderStroke(1.dp, colors.brandLine),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = Icons.Outlined.Forum,
                contentDescription = null,
                modifier = Modifier.size(13.dp),
                tint = colors.brandInk,
            )
            Text(
                text = "打开原对话",
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                color = colors.brandInk,
                maxLines = 1,
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CreateFolderSheet(
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var name by remember { mutableStateOf("") }
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "新建文件夹",
        subtitle = "整理和归档你生成的视频与图像作品",
    ) {
        DreaminaTextField(
            value = name,
            onValueChange = { name = it },
            label = "文件夹名称",
            placeholder = "例如：赛博朋克短片分镜",
            singleLine = true,
        )
        Spacer(modifier = Modifier.height(16.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSecondaryButton(
                text = "取消",
                onClick = onDismiss,
                modifier = Modifier.weight(1f),
            )
            DreaminaPrimaryButton(
                text = "创建",
                onClick = {
                    val trimmed = name.trim()
                    if (trimmed.isNotEmpty()) {
                        onConfirm(trimmed)
                        onDismiss()
                    }
                },
                enabled = name.trim().isNotEmpty(),
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RenameGroupSheet(
    initialName: String,
    onConfirm: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var name by remember(initialName) { mutableStateOf(initialName) }
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "重命名分组",
    ) {
        DreaminaTextField(
            value = name,
            onValueChange = { name = it },
            label = "新名称",
            singleLine = true,
        )
        Spacer(modifier = Modifier.height(16.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            DreaminaSecondaryButton(
                text = "取消",
                onClick = onDismiss,
                modifier = Modifier.weight(1f),
            )
            DreaminaPrimaryButton(
                text = "保存",
                onClick = {
                    val trimmed = name.trim()
                    if (trimmed.isNotEmpty()) {
                        onConfirm(trimmed)
                        onDismiss()
                    }
                },
                enabled = name.trim().isNotEmpty(),
                modifier = Modifier.weight(1f),
            )
        }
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
    val colors = DreaminaTheme.colors
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "移动到文件夹",
        subtitle = "选择一个目标文件夹进行归档",
    ) {
        Surface(
            onClick = {
                onDismiss()
                onRequestCreateFolder()
            },
            modifier = Modifier
                .fillMaxWidth()
                .tactilePress(),
            shape = RoundedCornerShape(12.dp),
            color = colors.brandSoft,
            border = BorderStroke(1.dp, colors.brandLine),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.CreateNewFolder,
                    contentDescription = null,
                    tint = colors.brandInk,
                    modifier = Modifier.size(18.dp),
                )
                Text(
                    text = "新建文件夹…",
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        LazyColumn(
            modifier = Modifier
                .fillMaxWidth()
                .height(260.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            item {
                val isUnfiled = currentFolderKey.isNullOrBlank() || currentFolderKey == unfiledKey
                FolderSelectRow(
                    label = "未归档",
                    count = null,
                    selected = isUnfiled,
                    onClick = {
                        onSelectFolder(unfiledKey)
                        onDismiss()
                    },
                )
            }
            items(folders, key = { it.key }) { folder ->
                FolderSelectRow(
                    label = folder.name,
                    count = folder.runCount,
                    selected = currentFolderKey == folder.key,
                    onClick = {
                        onSelectFolder(folder.key)
                        onDismiss()
                    },
                )
            }
        }
    }
}

@Composable
private fun FolderSelectRow(
    label: String,
    count: Int?,
    selected: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = RoundedCornerShape(12.dp),
        color = if (selected) colors.brandSoft else colors.surfaceSubtle,
        border = BorderStroke(1.dp, if (selected) colors.brandLine else colors.line),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.weight(1f),
            ) {
                Icon(
                    imageVector = Icons.Outlined.Folder,
                    contentDescription = null,
                    tint = if (selected) colors.brandInk else colors.muted,
                    modifier = Modifier.size(18.dp),
                )
                Text(
                    text = label,
                    style = MaterialTheme.typography.bodyMedium.copy(
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                    ),
                    color = if (selected) colors.brandInk else colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (count != null) {
                    Text(
                        text = "$count",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.faint,
                    )
                }
                if (selected) {
                    Icon(
                        imageVector = Icons.Outlined.Check,
                        contentDescription = null,
                        tint = colors.brandInk,
                        modifier = Modifier.size(18.dp),
                    )
                }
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

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "任务参数详情",
        subtitle = "ID: ${run.id}",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (run.idea.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "创作提示词",
                                style = MaterialTheme.typography.labelMedium,
                                color = colors.muted,
                            )
                            Surface(
                                onClick = {
                                    clipboard.setText(AnnotatedString(run.idea))
                                    copied = true
                                },
                                shape = CircleShape,
                                color = colors.surface,
                                border = BorderStroke(1.dp, colors.line),
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Icon(
                                        imageVector = if (copied) Icons.Outlined.Check else Icons.Outlined.ContentCopy,
                                        contentDescription = "复制提示词",
                                        modifier = Modifier.size(12.dp),
                                        tint = if (copied) colors.success else colors.ink,
                                    )
                                    Text(
                                        text = if (copied) "已复制" else "复制",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = if (copied) colors.success else colors.ink,
                                    )
                                }
                            }
                        }
                        Spacer(modifier = Modifier.height(6.dp))
                        Text(
                            text = run.idea,
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.ink,
                        )
                    }
                }
            }

            ParamRow("任务类型", CreationEngine.taskLabel(run.taskType))
            ParamRow("生成模型", CreationEngine.modelDisplayName(contract, run.taskType, run.jimengModel))
            if (run.ratio.isNotBlank()) ParamRow("画幅比例", run.ratio)
            if (run.width != null && run.height != null) {
                ParamRow("自定义尺寸", "${run.width} × ${run.height}")
            }
            if (run.resolution.isNotBlank()) ParamRow("清晰度", run.resolution)
            if (run.duration > 0) ParamRow("视频时长", "${run.duration} 秒")
            if (run.style.isNotBlank()) ParamRow("画面风格", run.style)
            ParamRow("当前状态", TasksFormatters.stageLabel(run))
            val effectiveCost = if (run.creditCost > 0) run.creditCost else run.estimatedCreditCost
            if (effectiveCost > 0) {
                ParamRow("消耗积分", "$effectiveCost 积分")
            }
            ParamRow("创建时间", TasksFormatters.formatFullTime(run.createdAt))

            if (!run.error.isNullOrBlank()) {
                HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = colors.dangerSoft,
                    border = BorderStroke(1.dp, colors.dangerLine),
                ) {
                    Text(
                        text = run.error.orEmpty(),
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.dangerInk,
                    )
                }
            }

            Spacer(modifier = Modifier.height(8.dp))
        }
    }
}

@Composable
private fun ParamRow(label: String, value: String) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 2.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.bodySmall,
            color = colors.muted,
        )
        Spacer(modifier = Modifier.width(12.dp))
        Text(
            text = value,
            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
            color = colors.ink,
        )
    }
}
