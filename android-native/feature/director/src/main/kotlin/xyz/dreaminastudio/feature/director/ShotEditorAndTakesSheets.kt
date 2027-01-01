package xyz.dreaminastudio.feature.director

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.media.DreaminaVideoPlayer
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.TakeGeneratePayload

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShotEditorBottomSheet(
    shot: StudioPlanShot,
    busy: Boolean,
    error: String?,
    onSave: (ShotEditPayload) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val canEditDuration = shot.mediaType == "video" && shot.taskType != "multiframe2video"

    var title by remember(shot.index, shot.title) { mutableStateOf(shot.title) }
    var prompt by remember(shot.index, shot.prompt) { mutableStateOf(shot.prompt) }
    var durationText by remember(shot.index, shot.duration) {
        mutableStateOf(shot.duration?.toString() ?: "")
    }
    var composition by remember(shot.index, shot.composition) { mutableStateOf(shot.composition) }
    var cut by remember(shot.index, shot.cut) { mutableStateOf(shot.cut) }

    val parsedDuration = durationText.trim().toIntOrNull()
    val durationError = if (canEditDuration && (parsedDuration == null || parsedDuration !in 1..30)) {
        "请输入 1 至 30 秒之间的整数时长"
    } else {
        null
    }
    val titleValid = title.trim().isNotEmpty()
    val promptValid = prompt.trim().isNotEmpty()
    val isValid = titleValid && promptValid && durationError == null

    DreaminaBottomSheet(
        onDismissRequest = { if (!busy) onDismiss() },
        title = "编辑分镜",
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            DreaminaTextField(
                value = title,
                onValueChange = { if (it.length <= 40) title = it },
                label = "镜头标题",
                placeholder = "例如：晨雾古桥远景",
                enabled = !busy,
                isError = !titleValid,
                supportingText = if (!titleValid) "镜头标题不能为空" else "${title.length} / 40",
            )

            DreaminaTextField(
                value = prompt,
                onValueChange = { if (it.length <= 5000) prompt = it },
                label = "生成提示词",
                placeholder = "描述画面主体、光影、镜头运动与氛围…",
                enabled = !busy,
                singleLine = false,
                isError = !promptValid,
                supportingText = if (!promptValid) "生成提示词不能为空" else "${prompt.length} / 5000",
            )

            if (shot.mediaType == "video") {
                if (canEditDuration) {
                    DreaminaTextField(
                        value = durationText,
                        onValueChange = { next ->
                            if (next.all { it.isDigit() } && next.length <= 2) {
                                durationText = next
                            }
                        },
                        label = "时长（秒）",
                        placeholder = "1 - 30",
                        enabled = !busy,
                        isError = durationError != null,
                        supportingText = durationError ?: "建议 4 - 15 秒",
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    )
                }

                DreaminaTextField(
                    value = composition,
                    onValueChange = { if (it.length <= 300) composition = it },
                    label = "构图与运镜",
                    placeholder = "例如：低机位缓慢推镜，前景留出留白",
                    enabled = !busy,
                    singleLine = false,
                    supportingText = "${composition.length} / 300",
                )

                DreaminaTextField(
                    value = cut,
                    onValueChange = { if (it.length <= 200) cut = it },
                    label = "下一镜如何衔接",
                    placeholder = "例如：镜头向右摇出接下一镜人物特写",
                    enabled = !busy,
                    singleLine = false,
                    supportingText = "${cut.length} / 200",
                )
            }

            if (!error.isNullOrBlank()) {
                StudioNote(error, tone = BadgeTone.Danger)
            }

            StudioPillButton(
                if (busy) "保存中…" else "保存",
                {
                    onSave(
                        ShotEditPayload(
                            title = title.trim(),
                            prompt = prompt.trim(),
                            composition = if (shot.mediaType == "video") composition.trim() else null,
                            cut = if (shot.mediaType == "video") cut.trim() else null,
                            duration = if (canEditDuration) parsedDuration else null,
                        ),
                    )
                },
                Modifier.fillMaxWidth().padding(top = 4.dp),
                enabled = !busy && isValid,
            )
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShotTakesBottomSheet(
    shot: StudioPlanShot,
    editable: Boolean,
    busy: Boolean,
    takesQuote: TakeGeneratePayload?,
    isLoadingQuote: Boolean,
    error: String?,
    serverConfig: ServerConfig,
    okHttpClient: OkHttpClient,
    onQuote: (String) -> Unit,
    onDismissQuote: () -> Unit,
    onGenerate: (TakeGeneratePayload) -> Unit,
    onSelect: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val takes = shot.takes
    val activeStatuses = setOf("queued", "generating", "reconciling")
    val waiting = takes.any { it.status in activeStatuses }
    val canTrial = shot.references.none { it.pending }
    var previewImageUrl by remember { mutableStateOf<String?>(null) }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = if (shot.reselectTake) "比较版本" else "试拍与构图") {
        Column(
            modifier = Modifier.fillMaxWidth().heightIn(max = 640.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (shot.reselectTake) {
                StudioNote("原来的视频不可用了。采用下面已有的版本，不用再付积分。", tone = BadgeTone.Warm)
            }
            if (editable) {
                val ready = !busy && !waiting && !isLoadingQuote
                StudioGroup {
                    row("出构图", subtitle = "先出一张图，快速定画面", enabled = ready, chevron = true, onClick = { onQuote("frame") })
                    row(
                        "试生成视频",
                        subtitle = if (canTrial) "先看一版动态效果" else "参考图生成好以后才能试",
                        enabled = ready && canTrial, chevron = true, onClick = { onQuote("video") },
                    )
                }
            }

            if (isLoadingQuote) StudioNote("正在计算积分…")

            if (editable && takesQuote != null) {
                Column(Modifier.fillMaxWidth().background(colors.card, MaterialTheme.shapes.medium).padding(14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            if (takesQuote.kind == "frame") "出一张构图" else "试生成一版视频", modifier = Modifier.weight(1f),
                            style = MaterialTheme.typography.bodyLarge, color = colors.ink,
                        )
                        Text("${takesQuote.expectedCredits} 积分", style = MaterialTheme.typography.bodyMedium, color = colors.muted)
                    }
                    Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        StudioPillButton(
                            "取消", onDismissQuote, Modifier.weight(0.4f), enabled = !busy, height = 44.dp,
                            container = colors.surfaceSubtle, contentColor = colors.ink,
                        )
                        StudioPillButton(
                            if (busy) "提交中…" else "确认试生成", { onGenerate(takesQuote) }, Modifier.weight(0.6f),
                            enabled = !busy && !waiting, height = 44.dp,
                        )
                    }
                }
            }

            if (!error.isNullOrBlank()) StudioNote(error, tone = BadgeTone.Danger)

            if (takes.isEmpty()) {
                DreaminaEmptyState(
                    icon = { Icon(StudioIcons.MovieCreation, contentDescription = null, modifier = Modifier.size(24.dp)) },
                    title = "还没有试拍",
                    subtitle = "先出构图定画面，或试几版视频，再采用最好的一版。",
                )
            }
            takes.forEachIndexed { index, take ->
                val isAdopted = take.id == shot.preferredRunId
                val statusLabel = if (isAdopted) "已采用" else (RUN_STATUS_LABELS[take.status] ?: take.status)
                val resolvedUrl = take.url?.takeIf { it.isNotBlank() }?.let { serverConfig.resolveUrl(it) }
                Column(
                    Modifier.fillMaxWidth().background(colors.card, MaterialTheme.shapes.medium).padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            "${if (take.kind == "frame") "构图" else "视频"} ${index + 1}", modifier = Modifier.weight(1f),
                            style = MaterialTheme.typography.bodyLarge, color = colors.ink,
                        )
                        Text(
                            statusLabel, style = MaterialTheme.typography.bodySmall,
                            color = when {
                                take.status == "failed" -> colors.dangerInk
                                isAdopted -> colors.brandInk
                                else -> colors.muted
                            },
                        )
                    }

                    if (resolvedUrl != null) {
                        if (take.kind == "frame") {
                            val req = remember(context, resolvedUrl) {
                                ImageRequest.Builder(context).data(resolvedUrl).crossfade(true).build()
                            }
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .aspectRatio(16f / 9f)
                                    .clip(MaterialTheme.shapes.small)
                                    .background(colors.cinemaBg)
                                    .clickable { previewImageUrl = resolvedUrl },
                            ) {
                                SubcomposeAsyncImage(
                                    model = req,
                                    contentDescription = "${shot.title} 构图预览 ${index + 1}",
                                    contentScale = ContentScale.Fit,
                                    modifier = Modifier.fillMaxSize(),
                                    loading = { DreaminaShimmerBox(modifier = Modifier.fillMaxSize()) },
                                )
                            }
                        } else {
                            DreaminaVideoPlayer(
                                url = resolvedUrl,
                                okHttpClient = okHttpClient,
                                isActivePage = true,
                                autoPlay = false,
                                modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(MaterialTheme.shapes.small),
                            )
                        }
                    } else if (take.status in activeStatuses) {
                        Box(
                            Modifier.fillMaxWidth().height(84.dp).background(colors.surfaceSoft, MaterialTheme.shapes.small),
                            contentAlignment = Alignment.Center,
                        ) { CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp, color = colors.muted) }
                    }

                    if (take.status == "failed" && !take.error.isNullOrBlank()) {
                        Text(take.error!!, style = MaterialTheme.typography.bodySmall, color = colors.dangerInk)
                    }

                    if (take.kind == "video" &&
                        take.status == "completed" &&
                        (!shot.reselectTake || !take.url.isNullOrBlank()) &&
                        !isAdopted &&
                        editable &&
                        canTrial
                    ) {
                        StudioPillButton(
                            "采用这一版", { onSelect(take.id) }, Modifier.fillMaxWidth(), height = 44.dp,
                            enabled = !busy && shot.state != "generating" && shot.state != "reviewing",
                        )
                    }
                }
            }
        }
    }

    if (previewImageUrl != null) {
        FullscreenImagePreviewDialog(
            url = previewImageUrl!!,
            onDismiss = { previewImageUrl = null },
        )
    }
}
