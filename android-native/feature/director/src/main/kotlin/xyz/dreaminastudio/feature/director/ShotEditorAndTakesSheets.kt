package xyz.dreaminastudio.feature.director

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CheckCircleOutline
import androidx.compose.material.icons.rounded.MovieCreation
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaEmptyState
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.media.DreaminaVideoPlayer
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.TakeGeneratePayload
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import java.util.UUID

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
        subtitle = "调整镜头标题、生成提示词与运镜衔接，保存后立即同步方案",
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
                ActionInfoNote(
                    text = error,
                    tone = BadgeTone.Danger,
                    icon = Icons.Rounded.WarningAmber,
                )
            }

            Spacer(modifier = Modifier.height(4.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                DreaminaSecondaryButton(
                    text = "取消编辑",
                    onClick = onDismiss,
                    enabled = !busy,
                    modifier = Modifier.weight(0.4f),
                )
                DreaminaPrimaryButton(
                    text = "保存分镜",
                    onClick = {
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
                    enabled = !busy && isValid,
                    loading = busy,
                    modifier = Modifier.weight(0.6f),
                )
            }

            if (colors.isDark) {
                Spacer(modifier = Modifier.height(4.dp))
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShotTakesBottomSheet(
    shot: StudioPlanShot,
    editable: Boolean,
    busy: Boolean,
    takesQuote: TakeQuoteResponse?,
    takesQuoteKind: String?,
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

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "试拍与构图版本",
        subtitle = shot.title.ifBlank { "镜头试拍" },
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (editable) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    DreaminaSecondaryButton(
                        text = "出构图",
                        onClick = { onQuote("frame") },
                        enabled = !busy && !waiting && !isLoadingQuote,
                        modifier = Modifier.weight(1f),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Outlined.Image,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
                    DreaminaPrimaryButton(
                        text = "试生成视频",
                        onClick = { onQuote("video") },
                        enabled = !busy && !waiting && !isLoadingQuote && canTrial,
                        modifier = Modifier.weight(1f),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Rounded.MovieCreation,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
                }

                if (!canTrial) {
                    ActionInfoNote(
                        text = "存在待生成的参考素材，参考图就绪后即可试生成视频。",
                        tone = BadgeTone.Warm,
                    )
                }
            }

            if (isLoadingQuote) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Row(
                        modifier = Modifier.padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(16.dp),
                            strokeWidth = 2.dp,
                            color = colors.brand,
                        )
                        Text(
                            text = "正在计算试生成积分…",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.muted,
                        )
                    }
                }
            }

            if (takesQuote != null && takesQuoteKind != null) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = colors.warmSoft,
                    border = BorderStroke(1.dp, colors.warmLine),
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
                                text = if (takesQuoteKind == "frame") "构图预览报价" else "视频试拍报价",
                                style = MaterialTheme.typography.titleSmall,
                                color = colors.warmInk,
                            )
                            DreaminaStatusBadge(
                                text = "${takesQuote.credits} 积分",
                                tone = BadgeTone.Warm,
                            )
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            DreaminaSecondaryButton(
                                text = "取消",
                                onClick = onDismissQuote,
                                enabled = !busy,
                                modifier = Modifier.weight(0.38f),
                            )
                            DreaminaPrimaryButton(
                                text = "确认试生成",
                                onClick = {
                                    onGenerate(
                                        TakeGeneratePayload(
                                            kind = takesQuoteKind,
                                            expectedCredits = takesQuote.credits,
                                            nonce = UUID.randomUUID().toString(),
                                        ),
                                    )
                                },
                                enabled = !busy && !waiting,
                                loading = busy,
                                modifier = Modifier.weight(0.62f),
                                leadingIcon = {
                                    Icon(
                                        imageVector = Icons.Rounded.AutoAwesome,
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                },
                            )
                        }
                    }
                }
            }

            if (!error.isNullOrBlank()) {
                ActionInfoNote(
                    text = error,
                    tone = BadgeTone.Danger,
                    icon = Icons.Rounded.WarningAmber,
                )
            }

            if (takes.isEmpty()) {
                DreaminaEmptyState(
                    icon = {
                        Icon(
                            imageVector = Icons.Rounded.MovieCreation,
                            contentDescription = null,
                            modifier = Modifier.size(26.dp),
                        )
                    },
                    title = "暂无试拍版本",
                    subtitle = "点击上方「出构图」快速定画面，或「试生成视频」比较不同版本后采用最佳结果。",
                )
            } else {
                takes.forEachIndexed { index, take ->
                    val isAdopted = take.id == shot.preferredRunId
                    val statusLabel = if (isAdopted) "已采用" else (RUN_STATUS_LABELS[take.status] ?: take.status)
                    val tone = when {
                        isAdopted || take.status == "completed" -> BadgeTone.Success
                        take.status == "failed" -> BadgeTone.Danger
                        take.status in activeStatuses -> BadgeTone.Brand
                        else -> BadgeTone.Neutral
                    }
                    val resolvedUrl = take.url?.takeIf { it.isNotBlank() }?.let { serverConfig.resolveUrl(it) }

                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        color = colors.surfaceElevated,
                        border = BorderStroke(1.dp, if (isAdopted) colors.successLine else colors.line),
                    ) {
                        Column(
                            modifier = Modifier.padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = "${if (take.kind == "frame") "构图预览" else "视频"} #${index + 1}",
                                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.ink,
                                )
                                DreaminaStatusBadge(text = statusLabel, tone = tone)
                            }

                            if (resolvedUrl != null) {
                                if (take.kind == "frame") {
                                    val req = remember(context, resolvedUrl) {
                                        ImageRequest.Builder(context)
                                            .data(resolvedUrl)
                                            .crossfade(true)
                                            .build()
                                    }
                                    Box(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .aspectRatio(16f / 9f)
                                            .clip(RoundedCornerShape(10.dp))
                                            .background(colors.cinemaBg)
                                            .clickable { previewImageUrl = resolvedUrl },
                                    ) {
                                        SubcomposeAsyncImage(
                                            model = req,
                                            contentDescription = "${shot.title} 构图预览 ${index + 1}",
                                            contentScale = ContentScale.Fit,
                                            modifier = Modifier.fillMaxSize(),
                                            loading = {
                                                DreaminaShimmerBox(modifier = Modifier.fillMaxSize())
                                            },
                                        )
                                    }
                                } else {
                                    DreaminaVideoPlayer(
                                        url = resolvedUrl,
                                        okHttpClient = okHttpClient,
                                        isActivePage = true,
                                        autoPlay = false,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .aspectRatio(16f / 9f)
                                            .clip(RoundedCornerShape(10.dp)),
                                    )
                                }
                            } else if (take.status in activeStatuses) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(84.dp)
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(colors.surfaceSubtle),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        CircularProgressIndicator(
                                            modifier = Modifier.size(16.dp),
                                            strokeWidth = 2.dp,
                                            color = colors.brand,
                                        )
                                        Text(
                                            text = statusLabel,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = colors.muted,
                                        )
                                    }
                                }
                            }

                            if (take.status == "failed" && !take.error.isNullOrBlank()) {
                                Text(
                                    text = take.error!!,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = colors.dangerInk,
                                )
                            }

                            if (take.kind == "video" &&
                                take.status == "completed" &&
                                !isAdopted &&
                                editable &&
                                canTrial
                            ) {
                                DreaminaPrimaryButton(
                                    text = "采用此版本",
                                    onClick = { onSelect(take.id) },
                                    enabled = !busy && shot.state != "generating" && shot.state != "reviewing",
                                    modifier = Modifier.fillMaxWidth(),
                                    leadingIcon = {
                                        Icon(
                                            imageVector = Icons.Rounded.CheckCircleOutline,
                                            contentDescription = null,
                                            modifier = Modifier.size(16.dp),
                                        )
                                    },
                                )
                            }
                        }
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
