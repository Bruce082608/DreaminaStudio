package xyz.dreaminastudio.feature.tasks

import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.DriveFileMove
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.AutoFixHigh
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Hd
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.media.DreaminaVideoPlayer
import xyz.dreaminastudio.core.media.MediaExportState
import xyz.dreaminastudio.core.media.ZoomableImageViewer
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.ServerConfig

@Composable
fun FullscreenMediaViewer(
    viewerState: FullscreenViewerState,
    contractState: CreationContractState,
    serverConfig: ServerConfig,
    okHttpClient: OkHttpClient,
    exportState: MediaExportState,
    folders: List<OutputFolder>,
    unfiledKey: String,
    onClose: () -> Unit,
    onSaveToGallery: (url: String, filename: String, mimeType: String) -> Unit,
    onShareMedia: (context: Context, url: String, filename: String, mimeType: String) -> Unit,
    onRemix: (AgentRun) -> Unit,
    onRetryDetail: () -> Unit,
    onToggleRetry: (AgentRun, Boolean) -> Unit,
    onOpenFollowUp: (AgentRun, FollowUpKind) -> Unit,
    onMoveToFolder: (runId: String, folderKey: String) -> Unit,
    onCreateFolder: (name: String) -> Unit,
    onDeleteRun: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val run = viewerState.run
    val contract = contractState.contract
    val availability = contractState.availability

    val mediaItems = remember(run.id, run.finalVideoUrl, run.previewUrl, run.scenes, serverConfig) {
        TasksFormatters.resolveViewerItems(run, serverConfig)
    }

    val canFinalize = remember(contract, run, availability) {
        CreationEngine.canFinalizeRun(contract, run, availability)
    }
    val canUpscale = remember(contract, run, availability) {
        CreationEngine.canUpscaleRun(contract, run, availability)
    }

    var chromeVisible by remember { mutableStateOf(true) }
    var menuExpanded by remember { mutableStateOf(false) }
    var showParamsSheet by remember { mutableStateOf(false) }
    var showMoveSheet by remember { mutableStateOf(false) }
    var showCreateFolderSheet by remember { mutableStateOf(false) }
    var showDeleteConfirm by remember(run.id) { mutableStateOf(false) }
    var confirmRetry by remember(run.id, run.autoRetry?.revision) { mutableStateOf(false) }

    val pagerState = rememberPagerState(
        initialPage = viewerState.initialIndex.coerceIn(0, (mediaItems.size - 1).coerceAtLeast(0)),
        pageCount = { mediaItems.size.coerceAtLeast(1) },
    )
    val currentItem = mediaItems.getOrNull(pagerState.currentPage)

    Dialog(
        onDismissRequest = onClose,
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
            decorFitsSystemWindows = false,
        ),
    ) {
        BackHandler(onBack = onClose)

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(colors.cinemaBg),
        ) {
            if (mediaItems.isEmpty()) {
                ViewerEmptyOrErrorContent(
                    run = run,
                    isLoadingDetail = viewerState.isLoadingDetail,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                HorizontalPager(
                    state = pagerState,
                    modifier = Modifier.fillMaxSize(),
                ) { page ->
                    val item = mediaItems[page]
                    if (item.isVideo) {
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(
                                    top = if (chromeVisible) 68.dp else 0.dp,
                                    bottom = if (chromeVisible) 108.dp else 0.dp,
                                ),
                        ) {
                            DreaminaVideoPlayer(
                                url = item.url,
                                okHttpClient = okHttpClient,
                                isActivePage = pagerState.currentPage == page,
                                autoPlay = true,
                                modifier = Modifier.fillMaxSize(),
                            )
                        }
                    } else {
                        ZoomableImageViewer(
                            url = item.url,
                            contentDescription = TasksFormatters.runTitle(run),
                            modifier = Modifier.fillMaxSize(),
                            onTap = { chromeVisible = !chromeVisible },
                        )
                    }
                }
            }

            // Top translucent cinema header bar
            AnimatedVisibility(
                visible = chromeVisible,
                enter = fadeIn(tween(180)) + slideInVertically { -it / 2 },
                exit = fadeOut(tween(180)) + slideOutVertically { -it / 2 },
                modifier = Modifier.align(Alignment.TopCenter),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    Color(0xD909090B),
                                    Color.Transparent,
                                ),
                            ),
                        )
                        .statusBarsPadding()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        DreaminaGlassIconButton(onClick = onClose) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                                contentDescription = "关闭",
                                modifier = Modifier.size(20.dp),
                            )
                        }

                        // Model / Ratio / Resolution pill
                        Surface(
                            shape = CircleShape,
                            color = colors.surfaceGlass,
                            border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                            modifier = Modifier
                                .weight(1f, fill = false)
                                .padding(horizontal = 10.dp),
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                val metaText = buildList {
                                    add(TasksFormatters.modelBadgeLabel(contract, run))
                                    if (run.ratio.isNotBlank()) add(run.ratio)
                                    if (run.resolution.isNotBlank()) add(run.resolution)
                                }.joinToString(" · ")
                                Text(
                                    text = metaText,
                                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                                    color = Color.White,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f, fill = false),
                                )
                                if (mediaItems.size > 1) {
                                    Surface(
                                        shape = CircleShape,
                                        color = Color.White.copy(alpha = 0.16f),
                                    ) {
                                        Text(
                                            text = "${pagerState.currentPage + 1}/${mediaItems.size}",
                                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp),
                                            style = MaterialTheme.typography.labelSmall.copy(
                                                fontFeatureSettings = "tnum",
                                            ),
                                            color = Color.White,
                                        )
                                    }
                                }
                            }
                        }

                        Box {
                            DreaminaGlassIconButton(onClick = { menuExpanded = true }) {
                                Icon(
                                    imageVector = Icons.Rounded.MoreVert,
                                    contentDescription = "更多选项",
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                            DropdownMenu(
                                expanded = menuExpanded,
                                onDismissRequest = { menuExpanded = false },
                                containerColor = colors.surfaceOpaque,
                            ) {
                                DropdownMenuItem(
                                    text = { Text("任务参数详情") },
                                    leadingIcon = {
                                        Icon(Icons.Outlined.Info, contentDescription = null)
                                    },
                                    onClick = {
                                        menuExpanded = false
                                        showParamsSheet = true
                                    },
                                )
                                DropdownMenuItem(
                                    text = { Text("移动到文件夹") },
                                    leadingIcon = {
                                        Icon(Icons.AutoMirrored.Outlined.DriveFileMove, contentDescription = null)
                                    },
                                    onClick = {
                                        menuExpanded = false
                                        showMoveSheet = true
                                    },
                                )
                                DropdownMenuItem(
                                    text = { Text("删除记录", color = colors.dangerInk) },
                                    leadingIcon = {
                                        Icon(
                                            Icons.Outlined.DeleteOutline,
                                            contentDescription = null,
                                            tint = colors.dangerInk,
                                        )
                                    },
                                    onClick = {
                                        menuExpanded = false
                                        showDeleteConfirm = true
                                    },
                                )
                            }
                        }
                    }
                }
            }

            // Bottom frosted glass action dock
            AnimatedVisibility(
                visible = chromeVisible,
                enter = fadeIn(tween(180)) + slideInVertically { it / 2 },
                exit = fadeOut(tween(180)) + slideOutVertically { it / 2 },
                modifier = Modifier.align(Alignment.BottomCenter),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    Color.Transparent,
                                    Color(0xE609090B),
                                ),
                            ),
                        )
                        .navigationBarsPadding()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val retry = run.autoRetry
                    val retryMessage = viewerState.retryError ?: retry?.error
                    if (!retryMessage.isNullOrBlank()) {
                        FeedbackPill(text = retryMessage, isError = true)
                    } else if (retry?.enabled == true) {
                        FeedbackPill(text = "自动重试中 · 已重试 ${retry.attempts} 次", isError = false)
                    }
                    // Export feedback pill
                    when (exportState) {
                        is MediaExportState.Success -> {
                            FeedbackPill(text = exportState.message, isError = false)
                        }
                        is MediaExportState.Error -> {
                            FeedbackPill(text = exportState.message, isError = true)
                        }
                        else -> Unit
                    }

                    Surface(
                        shape = RoundedCornerShape(22.dp),
                        color = colors.surfaceGlass,
                        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                    ) {
                        Row(
                            modifier = Modifier
                                .horizontalScroll(rememberScrollState())
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (currentItem != null) {
                                val isExporting = exportState is MediaExportState.InProgress
                                val isSaved = exportState is MediaExportState.Success
                                val saveLabel = when (exportState) {
                                    is MediaExportState.InProgress -> {
                                        if (exportState.percent > 0) "${exportState.percent}%" else "保存中"
                                    }
                                    is MediaExportState.Success -> "已保存"
                                    else -> "保存相册"
                                }
                                DockActionButton(
                                    label = saveLabel,
                                    icon = if (isSaved) Icons.Rounded.Check else Icons.Rounded.Download,
                                    isLoading = isExporting,
                                    highlightColor = if (isSaved) Color(0xFF96D2A3) else Color.White,
                                    onClick = {
                                        if (!isExporting) {
                                            onSaveToGallery(
                                                currentItem.url,
                                                currentItem.filename,
                                                currentItem.mimeType,
                                            )
                                        }
                                    },
                                )

                                DockActionButton(
                                    label = "分享",
                                    icon = Icons.Rounded.Share,
                                    onClick = {
                                        onShareMedia(
                                            context,
                                            currentItem.url,
                                            currentItem.filename,
                                            currentItem.mimeType,
                                        )
                                    },
                                )
                            }

                            when {
                                viewerState.retryRequest != null -> DockActionButton(
                                    label = "更新中", icon = Icons.Rounded.Refresh, isLoading = true, onClick = {},
                                )
                                viewerState.canStopRetry -> DockActionButton(
                                    label = "停止自动重试", icon = Icons.Rounded.Refresh,
                                    onClick = { onToggleRetry(run, false) },
                                )
                                viewerState.canEnableRetry -> DockActionButton(
                                    label = "开启自动重试", icon = Icons.Rounded.Refresh,
                                    onClick = { confirmRetry = true },
                                )
                                !viewerState.hasCurrentDetail && viewerState.remixSource != null &&
                                    (run.status == "failed" || run.autoRetryRootId != null) -> DockActionButton(
                                        label = "刷新重试状态", icon = Icons.Rounded.Refresh,
                                        isLoading = viewerState.isLoadingDetail, onClick = onRetryDetail,
                                    )
                            }
                            val source = viewerState.remixSource
                            if (source == null) {
                                DockActionButton(
                                    label = if (viewerState.isLoadingDetail) "加载详情中" else "重试加载详情",
                                    icon = Icons.Rounded.Refresh,
                                    isLoading = viewerState.isLoadingDetail,
                                    onClick = onRetryDetail,
                                )
                            } else {
                                DockActionButton(
                                    label = "做同款",
                                    icon = Icons.Rounded.AutoAwesome,
                                    highlightColor = Color(0xFFC5C8FF),
                                    onClick = {
                                        onRemix(source)
                                        onClose()
                                    },
                                )
                            }

                            if (canFinalize) {
                                DockActionButton(
                                    label = "转正片",
                                    icon = Icons.Outlined.AutoFixHigh,
                                    highlightColor = Color(0xFFFFE0A7),
                                    onClick = { onOpenFollowUp(run, FollowUpKind.FINALIZE) },
                                )
                            }

                            if (canUpscale) {
                                DockActionButton(
                                    label = "视频超分",
                                    icon = Icons.Outlined.Hd,
                                    highlightColor = Color(0xFFFFE0A7),
                                    onClick = { onOpenFollowUp(run, FollowUpKind.UPSCALE) },
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    if (showParamsSheet) {
        RunParamsDetailSheet(
            run = run,
            contract = contract,
            onDismiss = { showParamsSheet = false },
        )
    }

    if (showMoveSheet) {
        MoveToFolderSheet(
            folders = folders,
            unfiledKey = unfiledKey,
            currentFolderKey = run.folderKey,
            onSelectFolder = { targetKey -> onMoveToFolder(run.id, targetKey) },
            onRequestCreateFolder = { showCreateFolderSheet = true },
            onDismiss = { showMoveSheet = false },
        )
    }

    if (showCreateFolderSheet) {
        CreateFolderSheet(
            onConfirm = { name -> onCreateFolder(name) },
            onDismiss = { showCreateFolderSheet = false },
        )
    }

    if (confirmRetry && viewerState.canEnableRetry) {
        val cost = run.creditCost.takeIf { it > 0 } ?: run.estimatedCreditCost
        AlertDialog(
            onDismissRequest = { confirmRetry = false },
            containerColor = colors.surfaceOpaque,
            title = { Text("开启自动重试？") },
            text = {
                val pricing = if (cost > 0) "每次提交最多扣 $cost 积分。" else "每次提交可能扣除积分。"
                Text("将沿用本次任务的参数和素材，失败后继续尝试。$pricing 可在任务详情停止后续提交。")
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmRetry = false
                    onToggleRetry(run, true)
                }) { Text("确认开启") }
            },
            dismissButton = {
                TextButton(onClick = { confirmRetry = false }) { Text("取消") }
            },
        )
    }

    if (showDeleteConfirm) {
        AlertDialog(
            onDismissRequest = { showDeleteConfirm = false },
            containerColor = colors.surfaceOpaque,
            title = { Text("删除创作记录") },
            text = { Text("删除后将无法在任务与作品墙中恢复此记录，确定继续吗？") },
            confirmButton = {
                TextButton(
                    onClick = {
                        showDeleteConfirm = false
                        onDeleteRun(run.id)
                    },
                ) {
                    Text("确认删除", color = colors.dangerInk)
                }
            },
            dismissButton = {
                TextButton(onClick = { showDeleteConfirm = false }) {
                    Text("取消")
                }
            },
        )
    }
}

@Composable
private fun DockActionButton(
    label: String,
    icon: ImageVector,
    onClick: () -> Unit,
    isLoading: Boolean = false,
    highlightColor: Color = Color.White,
) {
    Surface(
        onClick = onClick,
        enabled = !isLoading,
        modifier = Modifier.tactilePress(enabled = !isLoading),
        shape = RoundedCornerShape(14.dp),
        color = Color.White.copy(alpha = 0.08f),
        border = BorderStroke(0.5.dp, Color.White.copy(alpha = 0.14f)),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (isLoading) {
                CircularProgressIndicator(
                    modifier = Modifier.size(16.dp),
                    strokeWidth = 2.dp,
                    color = highlightColor,
                )
            } else {
                Icon(
                    imageVector = icon,
                    contentDescription = label,
                    modifier = Modifier.size(17.dp),
                    tint = highlightColor,
                )
            }
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                color = highlightColor,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun FeedbackPill(
    text: String,
    isError: Boolean,
) {
    Surface(
        shape = CircleShape,
        color = if (isError) Color(0xCC991B1B) else Color(0xCC1B3B24),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.18f)),
    ) {
        Text(
            text = text,
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 6.dp),
            style = MaterialTheme.typography.labelSmall,
            color = Color.White,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun ViewerEmptyOrErrorContent(
    run: AgentRun,
    isLoadingDetail: Boolean,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    Box(
        modifier = modifier.padding(28.dp),
        contentAlignment = Alignment.Center,
    ) {
        if (isLoadingDetail) {
            CircularProgressIndicator(color = colors.warm)
        } else {
            Surface(
                shape = RoundedCornerShape(20.dp),
                color = colors.surfaceGlass,
                border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
            ) {
                Column(
                    modifier = Modifier.padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.ErrorOutline,
                        contentDescription = null,
                        modifier = Modifier.size(34.dp),
                        tint = colors.warm,
                    )
                    Text(
                        text = if (run.status == "failed") "任务生成失败" else "暂无可预览的媒体输出",
                        style = MaterialTheme.typography.titleMedium,
                        color = Color.White,
                    )
                    Text(
                        text = run.error?.takeIf { it.isNotBlank() } ?: if (run.summaryOnly) {
                            "任务详情未加载，请联网后重试。"
                        } else "你可以查看参数详情，或点击底部「做同款」重新发起创作。",
                        style = MaterialTheme.typography.bodySmall,
                        color = Color.White.copy(alpha = 0.72f),
                        textAlign = TextAlign.Center,
                    )
                }
            }
        }
    }
}
