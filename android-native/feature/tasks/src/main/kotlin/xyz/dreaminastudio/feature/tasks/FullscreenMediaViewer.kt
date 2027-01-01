package xyz.dreaminastudio.feature.tasks

import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.CircularProgressIndicator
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioDialog
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMediaAction
import xyz.dreaminastudio.core.designsystem.StudioMenu
import xyz.dreaminastudio.core.designsystem.StudioMenuItem
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioStage
import xyz.dreaminastudio.core.media.DreaminaVideoPlayer
import xyz.dreaminastudio.core.media.MediaExportState
import xyz.dreaminastudio.core.media.StagePoster
import xyz.dreaminastudio.core.media.ZoomableImageViewer
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.CreationContractState
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.ServerConfig

/** Room that a video leaves for the buttons above and below it. */
private val VideoTop = 68.dp
private val VideoBottom = 108.dp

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
    var confirmRetry by remember(run.id, run.autoRetry?.revision, run.creditCost) { mutableStateOf(false) }

    val pagerState = rememberPagerState(
        initialPage = viewerState.initialIndex.coerceIn(0, (mediaItems.size - 1).coerceAtLeast(0)),
        pageCount = { mediaItems.size.coerceAtLeast(1) },
    )
    val currentItem = mediaItems.getOrNull(pagerState.currentPage)

    val firstPage = remember { pagerState.currentPage }
    val isVideo = mediaItems.getOrNull(firstPage)?.isVideo == true
    val motion = DreaminaTheme.motion
    StudioStage(
        onClosed = onClose,
        mediaTop = if (isVideo) VideoTop else 0.dp,
        mediaBottom = if (isVideo) VideoBottom else 0.dp,
        sameMedia = { pagerState.currentPage == firstPage },
        chrome = { stage ->
            // Top bar: the same round buttons as the other pages, dark because they sit on media.
            AnimatedVisibility(
                visible = chromeVisible,
                enter = motion.show,
                exit = motion.hide,
                modifier = Modifier.align(Alignment.TopCenter),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().statusBarsPadding().padding(
                        start = StudioMetrics.PageMargin, end = StudioMetrics.PageMargin, top = StudioMetrics.TopBarAbove,
                    ),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DreaminaGlassIconButton(onClick = stage.close) {
                        Icon(StudioIcons.Close, contentDescription = "关闭", modifier = Modifier.size(20.dp))
                    }
                    Text(
                        text = buildList {
                            add(TasksFormatters.modelBadgeLabel(contract, run))
                            if (run.ratio.isNotBlank()) add(run.ratio)
                            if (run.resolution.isNotBlank()) add(run.resolution)
                            if (mediaItems.size > 1) add("${pagerState.currentPage + 1}/${mediaItems.size}")
                        }.filter { it.isNotBlank() }.joinToString(" · "),
                        modifier = Modifier.weight(1f).padding(horizontal = 12.dp),
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        color = Color.White.copy(alpha = 0.78f),
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Box {
                        DreaminaGlassIconButton(onClick = { menuExpanded = true }) {
                            Icon(StudioIcons.MoreHoriz, contentDescription = "更多选项", modifier = Modifier.size(20.dp))
                        }
                        StudioMenu(expanded = menuExpanded, onDismissRequest = { menuExpanded = false }) {
                            StudioMenuItem("任务详情", { menuExpanded = false; showParamsSheet = true }, icon = StudioIcons.Info)
                            StudioMenuItem("移动到文件夹", { menuExpanded = false; showMoveSheet = true }, icon = StudioIcons.DriveFileMove)
                            StudioMenuItem(
                                "删除记录", { menuExpanded = false; showDeleteConfirm = true }, icon = StudioIcons.DeleteOutline, danger = true,
                            )
                        }
                    }
                }
            }

            AnimatedVisibility(
                visible = chromeVisible,
                enter = motion.show,
                exit = motion.hide,
                modifier = Modifier.align(Alignment.BottomCenter),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(Brush.verticalGradient(listOf(Color.Transparent, colors.cinemaBg.copy(alpha = 0.88f))))
                        .navigationBarsPadding()
                        .padding(top = 28.dp, bottom = 16.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    val retry = run.autoRetry
                    val retryMessage = viewerState.retryError ?: retry?.error
                    if (!retryMessage.isNullOrBlank()) {
                        FeedbackLine(retryMessage, isError = true)
                    } else if (retry?.enabled == true) {
                        FeedbackLine("自动重试中，已重试 ${retry.attempts} 次")
                    }
                    when (exportState) {
                        is MediaExportState.Success -> FeedbackLine(exportState.message)
                        is MediaExportState.Error -> FeedbackLine(exportState.message, isError = true)
                        else -> Unit
                    }

                    Row(
                        modifier = Modifier
                            .horizontalScroll(rememberScrollState())
                            .padding(horizontal = StudioMetrics.PageMargin),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        val source = viewerState.remixSource
                        if (source == null) {
                            StudioMediaAction(
                                label = if (viewerState.isLoadingDetail) "加载详情中" else "重新加载详情",
                                icon = StudioIcons.Refresh,
                                loading = viewerState.isLoadingDetail,
                                onClick = onRetryDetail,
                            )
                        } else {
                            StudioMediaAction("做同款", StudioIcons.Repeat, primary = true) {
                                onRemix(source)
                                onClose()
                            }
                        }
                        if (currentItem != null) {
                            val exporting = exportState as? MediaExportState.InProgress
                            val saved = exportState is MediaExportState.Success
                            StudioMediaAction(
                                label = when {
                                    exporting != null -> if (exporting.percent > 0) "${exporting.percent}%" else "保存中"
                                    saved -> "已保存"
                                    else -> "保存"
                                },
                                icon = if (saved) StudioIcons.Check else StudioIcons.Download,
                                loading = exporting != null,
                            ) { onSaveToGallery(currentItem.url, currentItem.filename, currentItem.mimeType) }
                            StudioMediaAction("分享", StudioIcons.Share) {
                                onShareMedia(context, currentItem.url, currentItem.filename, currentItem.mimeType)
                            }
                        }
                        if (canFinalize) {
                            StudioMediaAction("转正片", StudioIcons.MovieCreation) { onOpenFollowUp(run, FollowUpKind.FINALIZE) }
                        }
                        if (canUpscale) {
                            StudioMediaAction("超分", StudioIcons.HighQuality) { onOpenFollowUp(run, FollowUpKind.UPSCALE) }
                        }
                        when {
                            viewerState.retryRequest != null ->
                            StudioMediaAction("更新中", StudioIcons.Refresh, loading = true) {}
                            viewerState.canStopRetry ->
                            StudioMediaAction("停止自动重试", StudioIcons.StopCircle) { onToggleRetry(run, false) }
                            viewerState.canEnableRetry ->
                            StudioMediaAction("自动重试", StudioIcons.Refresh) { confirmRetry = true }
                            !viewerState.hasCurrentDetail && source != null &&
                            (run.status == "failed" || run.autoRetryRootId != null) ->
                            StudioMediaAction("刷新重试状态", StudioIcons.Refresh, loading = viewerState.isLoadingDetail, onClick = onRetryDetail)
                        }
                    }
                }
            }
        },
    ) { stage ->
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
                val poster: (@Composable () -> Unit)? = stage.poster?.takeIf { page == firstPage }?.let { url -> { StagePoster(url) } }
                if (item.isVideo) {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(top = VideoTop, bottom = VideoBottom),
                    ) {
                        // The player is heavy to build, so it waits until the picture has landed.
                        if (stage.arrived) {
                            DreaminaVideoPlayer(
                                url = item.url,
                                okHttpClient = okHttpClient,
                                isActivePage = pagerState.currentPage == page,
                                autoPlay = true,
                                modifier = Modifier.fillMaxSize(),
                                poster = poster,
                            )
                        } else {
                            poster?.invoke()
                        }
                    }
                } else {
                    ZoomableImageViewer(
                        url = item.url,
                        contentDescription = TasksFormatters.runTitle(run),
                        modifier = Modifier.fillMaxSize(),
                        onTap = { chromeVisible = !chromeVisible },
                        placeholder = poster,
                    )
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

    val retryLimit = viewerState.retryCreditLimit
    if (confirmRetry && retryLimit != null) {
        val pricing = if (retryLimit > 0) "每次最多扣 $retryLimit 积分。" else "需要积分时会暂停。"
        StudioDialog(
            title = "开启自动重试？",
            text = "沿用这次任务的参数和素材，失败后继续尝试。$pricing 可以随时在这里停止。",
            onDismissRequest = { confirmRetry = false },
            confirmText = "开启",
            onConfirm = {
                confirmRetry = false
                onToggleRetry(run, true)
            },
        )
    }

    if (showDeleteConfirm) {
        StudioDialog(
            title = "删除这条记录？",
            text = "删除后无法恢复。",
            onDismissRequest = { showDeleteConfirm = false },
            confirmText = "删除",
            danger = true,
            onConfirm = {
                showDeleteConfirm = false
                onDeleteRun(run.id)
            },
        )
    }
}

@Composable
private fun FeedbackLine(text: String, isError: Boolean = false) {
    Text(
        text = text,
        modifier = Modifier.padding(horizontal = 24.dp),
        style = MaterialTheme.typography.bodySmall,
        color = if (isError) Color(0xFFF2A7A7) else Color.White.copy(alpha = 0.78f),
        textAlign = TextAlign.Center,
        maxLines = 2,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun ViewerEmptyOrErrorContent(
    run: AgentRun,
    isLoadingDetail: Boolean,
    modifier: Modifier = Modifier,
) {
    Box(modifier = modifier.padding(40.dp), contentAlignment = Alignment.Center) {
        if (isLoadingDetail) {
            CircularProgressIndicator(Modifier.size(28.dp), color = Color.White.copy(alpha = 0.78f), strokeWidth = 2.dp)
        } else {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = if (run.status == "failed") "生成失败" else "暂无可预览的内容",
                    style = MaterialTheme.typography.titleLarge,
                    color = Color.White,
                )
                Text(
                    text = run.displayError ?: if (run.summaryOnly) {
                        "任务详情未加载，请联网后重试。"
                    } else "可以在右上角查看任务详情，或点「做同款」重新生成。",
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.72f),
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}
