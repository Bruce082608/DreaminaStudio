package xyz.dreaminastudio.feature.director

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.LocalStudioFill
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioNote
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.studioFill
import xyz.dreaminastudio.core.media.ZoomableImageViewer
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.StudioShotReference
import xyz.dreaminastudio.core.model.generationErrorForDisplay

private val ACTIVE_STATUSES = setOf("queued", "generating", "reconciling")
private val DEFAULT_CONTRACT = CreationContract()

private val PLAN_STATUS_LABELS = mapOf(
    "pending" to "待确认",
    "running" to "生成中",
    "partial" to "已暂停",
    "completed" to "已完成",
    "failed" to "失败",
    "dismissed" to "已取消",
    "superseded" to "已被新方案替换",
)

private val CHANGE_STATUS_LABELS = mapOf(
    "pending" to "待确认",
    "running" to "处理中",
    "completed" to "已完成",
    "partial" to "部分完成",
    "failed" to "失败",
    "dismissed" to "已取消",
)

internal val RUN_STATUS_LABELS: Map<String, String> = mapOf(
    "queued" to "排队中",
    "generating" to "生成中",
    "reconciling" to "同步结果中",
    "completed" to "已完成",
    "failed" to "失败",
    "cancelled" to "已取消",
)

private val OUTCOME_LABELS: Map<String, String> = mapOf(
    "succeeded" to "成功",
    "failed" to "失败",
    "cancelled" to "已取消",
    "review_rejected" to "画面未通过审阅",
)

@Composable
fun DirectorActionCard(
    view: StudioActionView,
    serverConfig: ServerConfig,
    busy: Boolean,
    error: String?,
    onApprove: (ActionApprovalPayload) -> Unit,
    onDismiss: () -> Unit,
    onToggleAutopilot: (Boolean) -> Unit,
    onEditShot: (StudioPlanShot) -> Unit,
    onOpenTakes: (StudioPlanShot) -> Unit,
    onOpenRun: (String) -> Unit,
    onOpenShotInCreate: (StudioPlanShot) -> Unit,
    modifier: Modifier = Modifier,
) {
    var previewImageUrl by remember { mutableStateOf<String?>(null) }

    when (view.kind) {
        "cancel_runs", "delete_runs", "propose_cancel_runs", "propose_delete_runs" -> {
            RunChangeActionCard(
                view = view,
                busy = busy,
                error = error,
                onApprove = { onApprove(ActionApprovalPayload()) },
                onDismiss = onDismiss,
                onOpenRun = onOpenRun,
                modifier = modifier,
            )
        }

        else -> {
            ProductionPlanCard(
                view = view,
                serverConfig = serverConfig,
                busy = busy,
                error = error,
                onApprove = onApprove,
                onDismiss = onDismiss,
                onToggleAutopilot = onToggleAutopilot,
                onEditShot = onEditShot,
                onOpenTakes = onOpenTakes,
                onOpenRun = onOpenRun,
                onOpenShotInCreate = onOpenShotInCreate,
                onPreviewImage = { previewImageUrl = it },
                modifier = modifier,
            )
        }
    }

    if (previewImageUrl != null) {
        FullscreenImagePreviewDialog(
            url = previewImageUrl!!,
            onDismiss = { previewImageUrl = null },
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ProductionPlanCard(
    view: StudioActionView,
    serverConfig: ServerConfig,
    busy: Boolean,
    error: String?,
    onApprove: (ActionApprovalPayload) -> Unit,
    onDismiss: () -> Unit,
    onToggleAutopilot: (Boolean) -> Unit,
    onEditShot: (StudioPlanShot) -> Unit,
    onOpenTakes: (StudioPlanShot) -> Unit,
    onOpenRun: (String) -> Unit,
    onOpenShotInCreate: (StudioPlanShot) -> Unit,
    onPreviewImage: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    var reviewChoice by remember(view.actionId) { mutableStateOf<Int?>(null) }
    var showPrepShots by remember(view.actionId, view.status) {
        mutableStateOf(view.status != "pending")
    }
    var showMountedRefs by remember(view.actionId) { mutableStateOf(false) }

    val shots = view.shots
    val referencePhase = view.phase == "references"
    val videoPhase = view.phase == "video"
    val videoShots = if (referencePhase) view.videoShots else shots
    val reviewDisabled = view.reviewDisabled
    val reviewRetries = if (reviewDisabled) 0 else (reviewChoice ?: view.reviewRetries ?: 1)
    val reviewBudget = if (reviewDisabled) {
        0
    } else {
        videoShots
            .filter { it.mediaType == "video" && it.needsSubmission }
            .sumOf { it.credits * reviewRetries }
    }
    val itemLabel = if (referencePhase) "张参考图" else "个镜头"
    val submittedCount = shots.count { it.run != null }
    val remainingCredits = view.remainingCredits
        ?: shots.filter { it.run == null }.sumOf { it.credits }
    val balanceKnown = view.creditBalance != null
    val balance = view.creditBalance ?: 0
    val shortOfCredits = balanceKnown && balance < remainingCredits
    val decidable = view.status == "pending" || (view.status == "partial" && !view.awaitingRetryFollowup)
    val continueLabel = if (referencePhase && shots.all { it.state == "succeeded" }) "重试导入" else "继续生成"
    val approveLabel = when {
        referencePhase -> "确认生图"
        videoPhase -> "确认生成视频"
        else -> "确认并生成"
    }
    val openPlan = view.status !in setOf("dismissed", "superseded", "failed")
    val statusLabel = when {
        view.awaitingRetryFollowup -> "导演跟进中"
        view.awaitingDelivery -> "已生成，待交付"
        else -> PLAN_STATUS_LABELS[view.status] ?: "待确认"
    }

    val phaseTag = when {
        referencePhase -> "第一步 · 生成参考图"
        videoPhase -> "第二步 · 生成视频"
        else -> "制作方案"
    }
    val headerMeta = buildString {
        append(phaseTag)
        append(" · ${shots.size} $itemLabel")
        if (!referencePhase && view.videoDuration > 0.0) {
            append(" · ${formatDurationValue(view.videoDuration)} 秒")
        }
    }

    val shotList: @Composable (List<StudioPlanShot>, Boolean) -> Unit = { list, editable ->
        Column(Modifier.fillMaxWidth()) {
            list.forEachIndexed { idx, shot ->
                if (idx > 0) HorizontalDivider(thickness = 1.dp, color = colors.line)
                PlanShotRow(
                    shot = shot,
                    number = idx + 1,
                    serverConfig = serverConfig,
                    editable = editable,
                    busy = busy,
                    onEditShot = onEditShot,
                    onOpenTakes = onOpenTakes,
                    onOpenRun = onOpenRun,
                    onOpenShotInCreate = onOpenShotInCreate,
                    onPreviewImage = onPreviewImage,
                )
            }
        }
    }

    DirectorCard(modifier) {
        DirectorCardHeader(
            meta = headerMeta,
            title = view.title.ifBlank { "分镜制作方案" },
            status = statusLabel,
            running = view.status == "running",
            failed = view.status == "failed",
        )

        if (view.summary.isNotBlank()) {
            Text(
                view.summary, modifier = Modifier.padding(top = 8.dp),
                style = MaterialTheme.typography.bodyMedium, color = colors.muted,
            )
        }

        PlanParametersSection(view = view, videoShots = videoShots)

        if (referencePhase && decidable) {
            Hint("出图后会自动放进对应的分镜。${view.videoShotCount ?: videoShots.size} 个视频镜头会再让你确认一次。")
        }

        if (view.referenceShots.isNotEmpty()) {
            CollapsibleSectionHeader("已生成 ${view.referenceShots.size} 张参考图", showMountedRefs) { showMountedRefs = !showMountedRefs }
            AnimatedVisibility(visible = showMountedRefs) { shotList(view.referenceShots, false) }
        }

        if (shots.isNotEmpty()) {
            if (referencePhase && view.status == "pending") {
                CollapsibleSectionHeader("本次要生成的 ${shots.size} 张参考图", showPrepShots) { showPrepShots = !showPrepShots }
                AnimatedVisibility(visible = showPrepShots) { shotList(shots, openPlan) }
            } else {
                Spacer(Modifier.height(6.dp))
                shotList(shots, openPlan)
            }
        }

        if (referencePhase && videoShots.isNotEmpty()) {
            Text(
                "之后的 ${videoShots.size} 个分镜 · 约 ${formatDurationValue(view.videoDuration)} 秒",
                modifier = Modifier.padding(top = 16.dp),
                style = MaterialTheme.typography.titleMedium, color = colors.ink,
            )
            Text(
                "视频约 ${view.videoCredits ?: 0} 积分 · 整案约 ${view.projectCredits ?: 0} 积分" +
                    if (balanceKnown && view.projectCredits != null && balance < view.projectCredits!!) "，当前余额不够" else "",
                style = MaterialTheme.typography.bodySmall, color = colors.muted,
            )
            shotList(videoShots, openPlan)
        }

        if (decidable && !referencePhase && videoShots.any { it.mediaType == "video" }) {
            if (reviewDisabled) {
                Hint("无审查模式下不做自动画面审阅。")
            } else {
                Text(
                    "画面没通过审阅时自动重拍", modifier = Modifier.padding(top = 16.dp, bottom = 8.dp),
                    style = MaterialTheme.typography.bodyMedium, color = colors.ink,
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    listOf(0 to "只审阅", 1 to "每镜最多 1 次", 2 to "每镜最多 2 次").forEach { (value, label) ->
                        DreaminaSelectablePill(
                            selected = reviewRetries == value,
                            label = label,
                            enabled = !busy && view.autoFollow,
                            onClick = { reviewChoice = value },
                        )
                    }
                }
                Hint(
                    when {
                        view.autoFollow && reviewBudget > 0 -> "重拍最多另需 $reviewBudget 积分，按实际重拍扣费。"
                        !view.autoFollow -> "打开下面的「失败自动重提」后才能选。"
                        else -> "只检查明显的问题，不另外扣积分。"
                    },
                )
            }
        }

        if (view.status == "partial" && !view.awaitingRetryFollowup && !view.pauseReason.isNullOrBlank()) {
            Hint("已暂停：${view.pauseReason}", warn = true)
        }
        if (view.status == "running" && shots.isNotEmpty()) {
            val completedCount = shots.count { it.run?.status == "completed" || it.state == "succeeded" }
            val progressFraction = ((completedCount + submittedCount * 0.35f) / shots.size.coerceAtLeast(1)).coerceIn(0.06f, 1f)
            Spacer(modifier = Modifier.height(12.dp))
            DreaminaLiveProgressBar(progress = progressFraction, active = true)
            if (!view.awaitingDelivery && !view.awaitingRetryFollowup && submittedCount < shots.size) {
                Hint("已提交 $submittedCount / ${shots.size} $itemLabel，其余会自动排队。")
            }
        }
        if (view.status == "completed") {
            Hint(if (view.delivered) "全部镜头都生成好了，结果在对话里。" else "全部镜头已处理完，可以在「任务」里看结果。")
        }

        FollowUpNoteSection(view = view, busy = busy, onToggleAutopilot = onToggleAutopilot)

        if (!error.isNullOrBlank()) {
            StudioNote(error, modifier = Modifier.padding(top = 12.dp), tone = BadgeTone.Danger)
        }

        if (decidable) {
            Row(Modifier.padding(top = 16.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(
                        if (view.status == "partial") "还需 $remainingCredits 积分" else "本次 $remainingCredits 积分",
                        style = MaterialTheme.typography.titleMedium, color = colors.ink,
                    )
                    val note = listOfNotNull(
                        "余额 $balance".takeIf { balanceKnown },
                        "整案约 ${view.projectCredits}".takeIf { referencePhase && view.projectCredits != null },
                        "重拍最多另需 $reviewBudget".takeIf { !referencePhase && view.autoFollow && reviewBudget > 0 },
                    ).joinToString(" · ")
                    if (note.isNotBlank()) Text(note, style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
            }
            if (shortOfCredits) {
                StudioNote("积分不够，请先充值，或让 AI 导演精简方案。", modifier = Modifier.padding(bottom = 12.dp), tone = BadgeTone.Warm)
            }
            CardDecision(
                confirmText = if (view.status == "partial") continueLabel else approveLabel,
                busy = busy,
                enabled = !shortOfCredits && view.canApprovePlan,
                onDismiss = onDismiss,
                onConfirm = {
                    onApprove(
                        ActionApprovalPayload(
                            phase = view.phase,
                            expectedCredits = remainingCredits,
                            expectedUpdatedAt = view.updatedAt,
                            reviewRetries = if (referencePhase) null else if (!reviewDisabled && view.autoFollow) reviewRetries else 0,
                        ),
                    )
                },
            )
        }
    }
}

/** The light card that holds a plan or a request inside the conversation. */
@Composable
private fun DirectorCard(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    val colors = DreaminaTheme.colors
    CompositionLocalProvider(LocalStudioFill provides colors.surfaceElevated) {
        Column(
            modifier.fillMaxWidth().background(colors.surfaceSoft, RoundedCornerShape(20.dp)).padding(16.dp),
            content = content,
        )
    }
}

@Composable
private fun DirectorCardHeader(meta: String, title: String, status: String, running: Boolean, failed: Boolean) {
    val colors = DreaminaTheme.colors
    Row(Modifier.fillMaxWidth()) {
        Text(meta, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = colors.muted)
        Spacer(Modifier.width(12.dp))
        if (running) {
            DreaminaShimmerText(
                text = status, style = MaterialTheme.typography.bodySmall,
                baseColor = colors.muted, highlightColor = colors.ink, active = true,
            )
        } else {
            Text(status, style = MaterialTheme.typography.bodySmall, color = if (failed) colors.dangerInk else colors.muted)
        }
    }
    Text(title, modifier = Modifier.padding(top = 2.dp), style = MaterialTheme.typography.titleLarge, color = colors.ink)
}

@Composable
private fun Hint(text: String, warn: Boolean = false) {
    Text(
        text, modifier = Modifier.padding(top = 10.dp), style = MaterialTheme.typography.bodySmall,
        color = if (warn) DreaminaTheme.colors.warmInk else DreaminaTheme.colors.muted,
    )
}

@Composable
private fun CardDecision(
    confirmText: String,
    busy: Boolean,
    enabled: Boolean,
    onDismiss: () -> Unit,
    onConfirm: () -> Unit,
    danger: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        StudioPillButton(
            "不用了", onDismiss, Modifier.weight(0.4f), enabled = !busy, height = 44.dp,
            container = colors.surfaceElevated, contentColor = colors.ink,
        )
        StudioPillButton(
            if (busy) "处理中…" else confirmText, onConfirm, Modifier.weight(0.6f), enabled = enabled && !busy, height = 44.dp,
            container = if (danger) colors.danger else colors.ink,
            contentColor = if (danger && !colors.isDark) Color.White else colors.onInk,
        )
    }
}

@Composable
private fun PlanParametersSection(
    view: StudioActionView,
    videoShots: List<StudioPlanShot>,
) {
    val videos = videoShots.filter { it.mediaType == "video" }
    if (videos.isEmpty()) return
    val colors = DreaminaTheme.colors

    fun joinDistinct(selector: (StudioPlanShot) -> String?): String =
        videos.mapNotNull { selector(it)?.trim()?.takeIf { s -> s.isNotEmpty() } }.distinct().joinToString(" / ")

    val frameIds = videos
        .filter { it.taskType == "frames2video" }
        .flatMap { it.references }
        .map { it.id }
        .toSet()
    val prepImages = if (view.phase == "references") view.shots else view.referenceShots
    val frames = prepImages.filter { it.generatedReferenceId in frameIds || !it.preferredFrameImageModel.isNullOrBlank() }
    val frameModels = frames
        .filter { it.model.isNotBlank() }
        .map { shot ->
            val actual = CreationEngine.modelDisplayName(DEFAULT_CONTRACT, "text2image", shot.model)
            val pref = shot.preferredFrameImageModel
            if (!pref.isNullOrBlank() && pref != shot.model) {
                "$actual（首选 ${CreationEngine.modelDisplayName(DEFAULT_CONTRACT, "text2image", pref)}）"
            } else {
                actual
            }
        }
        .distinct()
        .joinToString(" / ")

    val fields = listOf(
        "生成方式" to joinDistinct { it.taskLabel },
        "单镜时长" to joinDistinct { it.duration?.let { d -> "$d 秒" } },
        "视频模型" to joinDistinct {
            it.model.takeIf { m -> m.isNotBlank() }
                ?.let { m -> CreationEngine.modelDisplayName(DEFAULT_CONTRACT, "text2video", m) }
        },
        "输出规格" to joinDistinct {
            listOf(it.ratio, it.resolution).filter { s -> s.isNotBlank() }.joinToString(" · ")
        },
        "补帧模型" to frameModels,
    ).filter { it.second.isNotBlank() }

    val shotStyles = videos.map { shot ->
        val style = shot.draft?.directorStyle?.trim().orEmpty()
        if (style.isNotEmpty() && shot.prompt.contains(style)) style else ""
    }
    val distinctStyles = shotStyles.filter { it.isNotEmpty() }.distinct()
    var showStyleText by remember(view.actionId) { mutableStateOf(false) }

    if (fields.isEmpty() && distinctStyles.isEmpty()) return

    Column(Modifier.fillMaxWidth().padding(top = 12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
        fields.forEach { (label, value) ->
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Text(label, modifier = Modifier.width(56.dp), style = MaterialTheme.typography.bodySmall, color = colors.muted)
                Text(value, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = colors.ink)
            }
        }
    }
    if (distinctStyles.isNotEmpty()) {
        CollapsibleSectionHeader("画风原文", showStyleText) { showStyleText = !showStyleText }
        AnimatedVisibility(visible = showStyleText) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                distinctStyles.forEach { style ->
                    Text(text = style, style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlanShotRow(
    shot: StudioPlanShot,
    number: Int,
    serverConfig: ServerConfig,
    editable: Boolean,
    busy: Boolean,
    onEditShot: (StudioPlanShot) -> Unit,
    onOpenTakes: (StudioPlanShot) -> Unit,
    onOpenRun: (String) -> Unit,
    onOpenShotInCreate: (StudioPlanShot) -> Unit,
    onPreviewImage: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    var detailsExpanded by remember(shot.index) { mutableStateOf(false) }
    var promptExpanded by remember(shot.index, shot.prompt) { mutableStateOf(false) }
    var copiedPrompt by remember(shot.index, shot.prompt) { mutableStateOf(false) }

    LaunchedEffect(copiedPrompt) {
        if (copiedPrompt) {
            delay(1500L)
            copiedPrompt = false
        }
    }

    val canEdit = editable && !shot.awaitingSettlement && shot.state !in setOf("generating", "reviewing")
    val canOpenDraft = editable && shot.references.none { it.pending }
    val style = shot.draft?.directorStyle?.trim().orEmpty()
    val styleHeader = if (style.isNotEmpty()) "画风：$style\n" else ""
    val scenePrompt = if (styleHeader.isNotEmpty() && shot.prompt.startsWith(styleHeader)) {
        shot.prompt.removePrefix(styleHeader)
    } else {
        shot.prompt
    }
    val previewLine = shot.composition.ifBlank { scenePrompt }
    val runStatus = shot.run?.status
    val isActiveRun = runStatus in ACTIVE_STATUSES
    val isShotRunning = isActiveRun || shot.state == "reviewing"
    val statusText = formatShotStatusText(shot)

    val failed = runStatus == "failed" || shot.status == "failed"
    Column(Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(
                    interactionSource = remember { MutableInteractionSource() }, indication = null,
                    onClickLabel = if (detailsExpanded) "收起镜头" else "展开镜头",
                ) { detailsExpanded = !detailsExpanded }
                .padding(top = 13.dp, bottom = 13.dp),
        ) {
            Text(
                number.toString(), modifier = Modifier.width(22.dp),
                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"), color = colors.muted,
            )
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        text = shot.title.ifBlank { "镜头 $number" } + if (shot.attempt > 1) "（第 ${shot.attempt} 次）" else "",
                        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                        color = colors.ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        "${shot.credits} 积分", modifier = Modifier.padding(start = 10.dp),
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"), color = colors.muted,
                    )
                    Icon(
                        if (detailsExpanded) StudioIcons.ExpandLess else StudioIcons.ExpandMore, contentDescription = null,
                        modifier = Modifier.padding(start = 4.dp).size(16.dp), tint = colors.muted,
                    )
                }
                if (previewLine.isNotBlank()) {
                    Text(
                        previewLine, style = MaterialTheme.typography.bodySmall, color = colors.muted,
                        maxLines = if (detailsExpanded) 6 else 2, overflow = TextOverflow.Ellipsis,
                    )
                }
                val meta = buildShotHeaderMeta(shot)
                if (isShotRunning) {
                    DreaminaShimmerText(
                        text = statusText, style = MaterialTheme.typography.bodySmall,
                        baseColor = colors.muted, highlightColor = colors.ink, active = true, maxLines = 2,
                    )
                } else {
                    Text(
                        text = listOf(meta, statusText).filter { it.isNotBlank() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = if (failed) colors.dangerInk else colors.faint,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                shot.quality?.let { quality ->
                    val label = when (quality.status) {
                        "passed" -> "画面审阅通过"
                        "rejected" -> "画面审阅没通过"
                        else -> "待人工复核"
                    }
                    Text(
                        if (quality.reason.isNotBlank()) "$label：${quality.reason}" else label,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (quality.status == "rejected") colors.dangerInk else colors.muted,
                    )
                }
                if (shot.attempt > 1 && !shot.retryReason.isNullOrBlank()) {
                    Text("重试原因：${shot.retryReason}", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }
            }
        }

        if (shot.references.isNotEmpty()) {
            LazyRow(
                modifier = Modifier.padding(start = 22.dp, bottom = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                itemsIndexed(shot.references) { refIndex, reference ->
                    val frameLabel = if (shot.taskType == "frames2video" && reference.mediaType == "image") {
                        listOf("首帧", "尾帧").getOrNull(refIndex)
                    } else {
                        null
                    }
                    ShotReferenceTile(
                        reference = reference,
                        frameLabel = frameLabel,
                        serverConfig = serverConfig,
                        onPreviewImage = onPreviewImage,
                    )
                }
            }
        }

        AnimatedVisibility(
            visible = detailsExpanded,
            enter = fadeIn() + expandVertically(),
            exit = fadeOut() + shrinkVertically(),
        ) {
            Column(
                modifier = Modifier.fillMaxWidth().padding(start = 22.dp, bottom = 14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                val specs = buildDetailSpecs(shot) + listOfNotNull(shot.cut.takeIf { it.isNotBlank() }?.let { "衔接：$it" })
                if (specs.isNotEmpty()) {
                    Text(specs.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = colors.muted)
                }

                if (shot.prompt.isNotBlank()) {
                    val isLongPrompt = shot.prompt.length > 160 || shot.prompt.count { it == '\n' } > 5
                    Column(Modifier.fillMaxWidth().background(studioFill(), MaterialTheme.shapes.small).padding(12.dp)) {
                        Text(
                            text = shot.prompt,
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.ink,
                            maxLines = if (isLongPrompt && !promptExpanded) 6 else Int.MAX_VALUE,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                            Text(
                                text = if (copiedPrompt) "已复制" else "复制提示词",
                                modifier = Modifier.clickable {
                                    copyToClipboard(context, "镜头提示词", shot.prompt)
                                    copiedPrompt = true
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                            if (isLongPrompt) {
                                Text(
                                    text = if (promptExpanded) "收起" else "展开全文",
                                    modifier = Modifier.clickable { promptExpanded = !promptExpanded },
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.muted,
                                )
                            }
                        }
                    }
                }

                if (shot.history.isNotEmpty()) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("之前试过 ${shot.history.size} 次", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                        shot.history.forEachIndexed { hIdx, item ->
                            val attemptNo = item.attempt ?: (hIdx + 1)
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(
                                    "第 $attemptNo 次 · ${OUTCOME_LABELS[item.outcome] ?: "未完成"}",
                                    style = MaterialTheme.typography.bodySmall, color = colors.ink,
                                )
                                if (!item.error.isNullOrBlank()) {
                                    Text(item.error!!, style = MaterialTheme.typography.bodySmall, color = colors.dangerInk)
                                }
                                if (!item.reason.isNullOrBlank()) {
                                    Text("调整原因：${item.reason}", style = MaterialTheme.typography.bodySmall, color = colors.muted)
                                }
                                if (item.prompt.isNotBlank()) {
                                    Text(
                                        item.prompt, style = MaterialTheme.typography.bodySmall, color = colors.muted,
                                        maxLines = 3, overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        // The result stays one tap away. Everything that changes the shot sits behind the row.
        if (shot.run != null || detailsExpanded) {
            FlowRow(
                modifier = Modifier.padding(start = 22.dp, bottom = 14.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (shot.run != null) {
                    ShotAction("打开结果", true) { onOpenRun(shot.preferredRunId ?: shot.run!!.id) }
                }
                if (detailsExpanded && editable) {
                    ShotAction("编辑", !busy && canEdit) { onEditShot(shot) }
                }
                if ((detailsExpanded || shot.reselectTake) && shot.mediaType == "video" && (editable || shot.takes.isNotEmpty())) {
                    ShotAction(
                        when {
                            shot.reselectTake -> "比较版本"
                            shot.takes.isNotEmpty() -> "试拍与构图 (${shot.takes.size})"
                            else -> "试拍与构图"
                        },
                        !busy,
                    ) { onOpenTakes(shot) }
                }
                if (detailsExpanded && editable) {
                    ShotAction("在创作里打开", canOpenDraft) { onOpenShotInCreate(shot) }
                }
            }
        }
    }
}

@Composable
private fun ShotAction(label: String, enabled: Boolean, onClick: () -> Unit) {
    val colors = DreaminaTheme.colors
    Surface(onClick = onClick, enabled = enabled, shape = CircleShape, color = colors.surfaceElevated) {
        Text(
            label, modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
            style = MaterialTheme.typography.bodySmall, color = if (enabled) colors.ink else colors.faint.copy(alpha = 0.6f),
        )
    }
}

@Composable
private fun ShotReferenceTile(
    reference: StudioShotReference,
    frameLabel: String?,
    serverConfig: ServerConfig,
    onPreviewImage: (String) -> Unit,
) {
    val colors = DreaminaTheme.colors
    val context = LocalContext.current
    val caption = frameLabel
        ?: reference.role?.takeIf { it.isNotBlank() }?.let { "@$it" }
        ?: reference.name.ifBlank { reference.id }
    val thumbUrl = remember(reference.id, serverConfig) {
        serverConfig.resolveUrl("/agent/uploads/${reference.id}/thumb")
    }
    val fullUrl = remember(reference.id, serverConfig) {
        serverConfig.resolveUrl("/agent/uploads/${reference.id}")
    }
    val previewable = !reference.pending && reference.mediaType == "image"

    Column(Modifier.width(64.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Box(
            modifier = Modifier
                .size(64.dp)
                .clip(MaterialTheme.shapes.small)
                .background(studioFill())
                .clickable(enabled = previewable) { if (fullUrl.isNotBlank()) onPreviewImage(fullUrl) },
            contentAlignment = Alignment.Center,
        ) {
            val placeholder = @Composable {
                Icon(
                    imageVector = when {
                        reference.pending -> StudioIcons.Schedule
                        reference.mediaType == "video" -> StudioIcons.Videocam
                        reference.mediaType == "audio" -> StudioIcons.Audiotrack
                        else -> StudioIcons.Image
                    },
                    contentDescription = if (reference.pending) "待生成" else null,
                    tint = colors.muted,
                    modifier = Modifier.size(18.dp),
                )
            }
            if (previewable && thumbUrl.isNotBlank()) {
                val req = remember(context, thumbUrl) {
                    ImageRequest.Builder(context).data(thumbUrl).crossfade(true).build()
                }
                SubcomposeAsyncImage(
                    model = req,
                    contentDescription = caption,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                    loading = { DreaminaShimmerBox(modifier = Modifier.fillMaxSize()) },
                    error = { Box(contentAlignment = Alignment.Center) { placeholder() } },
                )
            } else {
                placeholder()
            }
        }
        Text(
            if (reference.pending) "$caption 待生成" else caption,
            style = MaterialTheme.typography.labelSmall, color = colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

internal fun StudioActionView.retryPolicyNote(): String {
    val item = if (phase == "references") "参考图" else "镜头"
    val nextStep = when {
        phase != "references" -> "持续跟进至交付"
        autoExecute -> "出图后自动进入视频生成"
        else -> "出图后将素材挂到分镜"
    }
    val notice = retryNotice?.takeIf { !autoFollow && it.isNotBlank() }
    val risk = if (autoExecute) "重试总次数不限，可能额外扣积分。" else "可能再次扣费。"
    if (status == "pending") {
        val frequency = if (autoExecute) "每轮" else "每项"
        return notice.orEmpty() + "失败的${item}按原提示词重提，${frequency}最多 $maxAutoRetries 次。生成失败退回积分。$nextStep。" +
            if (autoExecute) risk else ""
    }
    return when {
        awaitingDelivery -> "作品已生成，可直接打开结果。AI 导演的交付消息稍后送达。"
        !autoFollow -> (notice ?: "自动重试已关闭。已提交的任务会继续处理。") + "开启后$risk"
        awaitingRetryFollowup -> "本轮重试已达到上限，AI 导演正在跟进。"
        status == "partial" -> "自动跟进已暂停。" + if (autoExecute) "继续生成后$risk" else ""
        directorBusy -> "AI 导演正在根据生成结果处理…"
        autoExecute -> "失败的${item}会单独重试，每轮 $maxAutoRetries 次后只微调提示词。$risk"
        else -> "失败的${item}会单独按原提示词重提，$nextStep。"
    }
}

@Composable
private fun FollowUpNoteSection(
    view: StudioActionView,
    busy: Boolean,
    onToggleAutopilot: (Boolean) -> Unit,
) {
    val colors = DreaminaTheme.colors

    if (view.status !in setOf("pending", "running", "partial")) return
    Row(
        modifier = Modifier.fillMaxWidth().padding(top = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text("失败自动重提", style = MaterialTheme.typography.bodyMedium, color = colors.ink)
            Text(view.retryPolicyNote(), style = MaterialTheme.typography.bodySmall, color = colors.muted)
        }
        Spacer(Modifier.width(12.dp))
        Switch(
            checked = view.autoFollow,
            onCheckedChange = { onToggleAutopilot(it) },
            enabled = !busy,
            colors = SwitchDefaults.colors(
                checkedThumbColor = colors.onBrand,
                checkedTrackColor = colors.brand,
            ),
        )
    }
}

@Composable
fun RunChangeActionCard(
    view: StudioActionView,
    busy: Boolean,
    error: String?,
    onApprove: () -> Unit,
    onDismiss: () -> Unit,
    onOpenRun: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val deleting = view.kind == "delete_runs" || view.kind == "propose_delete_runs"
    val statusLabel = CHANGE_STATUS_LABELS[view.status] ?: "待确认"
    val resultLabels = mapOf("cancelled" to "已取消", "deleted" to "已删除", "failed" to "未完成")

    DirectorCard(modifier) {
        DirectorCardHeader(
            meta = if (deleting) "删除记录" else "取消排队",
            title = "${view.runs.size} 个任务",
            status = statusLabel,
            running = view.status == "running",
            failed = view.status == "failed",
        )
        view.runs.forEachIndexed { index, run ->
            if (index > 0) HorizontalDivider(thickness = 1.dp, color = colors.line)
            val canOpen = run.result != "deleted" && !run.status.isNullOrBlank()
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(enabled = canOpen, onClickLabel = "打开任务 ${run.runId}") { onOpenRun(run.runId) }
                    .padding(vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
                    Text(
                        text = run.idea.ifBlank { if (view.status == "pending") "未命名任务" else run.runId },
                        style = MaterialTheme.typography.bodyMedium,
                        color = colors.ink,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    val statusPart = run.result?.let { resultLabels[it] } ?: run.status?.let { RUN_STATUS_LABELS[it] ?: it }
                    val meta = listOfNotNull(
                        run.taskLabel.takeIf { it.isNotBlank() },
                        statusPart,
                        run.runId.takeIf { view.status == "pending" },
                    ).joinToString(" · ")
                    val runError = generationErrorForDisplay(run.error)
                    if (meta.isNotBlank() || runError != null) {
                        Text(
                            text = meta + if (runError != null) "：$runError" else "",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (runError != null) colors.dangerInk else colors.muted,
                        )
                    }
                }
                if (canOpen) Icon(StudioIcons.ChevronRight, contentDescription = null, Modifier.size(18.dp), tint = colors.muted)
            }
        }
        if (deleting && view.status == "pending") Hint("删除后，记录和生成结果都无法恢复。", warn = true)
        if (!error.isNullOrBlank()) {
            StudioNote(error, modifier = Modifier.padding(top = 12.dp), tone = BadgeTone.Danger)
        }
        if (view.status == "pending") {
            Spacer(modifier = Modifier.height(14.dp))
            CardDecision(
                confirmText = if (deleting) "确认删除" else "确认取消",
                busy = busy, enabled = true, onDismiss = onDismiss, onConfirm = onApprove, danger = deleting,
            )
        }
    }
}

@Composable
private fun CollapsibleSectionHeader(title: String, expanded: Boolean, onToggle: () -> Unit) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth().padding(top = 6.dp).clickable(onClick = onToggle).heightIn(min = 40.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = colors.ink)
        Icon(
            imageVector = if (expanded) StudioIcons.ExpandLess else StudioIcons.ExpandMore,
            contentDescription = if (expanded) "收起" else "展开",
            tint = colors.muted,
            modifier = Modifier.size(16.dp),
        )
    }
}

@Composable
internal fun FullscreenImagePreviewDialog(
    url: String,
    onDismiss: () -> Unit,
) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(DreaminaTheme.colors.cinemaBg),
        ) {
            ZoomableImageViewer(
                url = url,
                contentDescription = "图片预览",
                modifier = Modifier.fillMaxSize(),
                onTap = onDismiss,
            )
            DreaminaGlassIconButton(
                onClick = onDismiss,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .statusBarsPadding()
                    .padding(16.dp),
            ) {
                Icon(
                    imageVector = StudioIcons.Close,
                    contentDescription = "关闭预览",
                    modifier = Modifier.size(20.dp),
                )
            }
        }
    }
}

private fun formatDurationValue(duration: Double): String =
    if (duration % 1.0 == 0.0) duration.roundToInt().toString() else duration.toString()

internal fun formatShotStatusText(shot: StudioPlanShot): String {
    if (shot.reselectTake) return "待选版本"
    if (shot.refundPending) return "等待退款"
    if (shot.awaitingSettlement) return "等待核对"
    if (shot.state == "reviewing") return "正在审阅画面"
    if (shot.state == "review_rejected") return "画面未通过审阅"
    val run = shot.run
    if (run != null) {
        val label = RUN_STATUS_LABELS[run.status] ?: run.status
        return when (run.status) {
            "generating" -> "$label ${run.progress}%"
            "failed" -> generationErrorForDisplay(run.error) ?: "生成失败"
            else -> label
        }
    }
    if (shot.status == "failed") return generationErrorForDisplay(shot.error) ?: "未提交"
    return if (shot.attempt > 1) "等待重新生成" else "待生成"
}

private fun buildShotHeaderMeta(shot: StudioPlanShot): String {
    val parts = buildList {
        if (shot.taskLabel.isNotBlank()) add(shot.taskLabel)
        if (shot.mediaType == "image") {
            if (shot.model.isNotBlank()) {
                add(CreationEngine.modelDisplayName(DEFAULT_CONTRACT, shot.taskType.ifBlank { "text2image" }, shot.model))
            }
            if (shot.generateNum > 1) add("${shot.generateNum} 张")
            if (shot.ratio.isNotBlank()) add(shot.ratio)
            if (shot.resolution.isNotBlank()) add(shot.resolution)
        } else {
            shot.duration?.let { add("$it 秒") }
        }
    }
    return parts.joinToString(" · ")
}

private fun buildDetailSpecs(shot: StudioPlanShot): List<String> {
    val output = listOf(shot.ratio, shot.resolution).filter { it.isNotBlank() }.joinToString(" · ")
    return buildList {
        if (shot.taskLabel.isNotBlank()) add(shot.taskLabel)
        if (shot.model.isNotBlank()) {
            val task = shot.taskType.ifBlank { if (shot.mediaType == "image") "text2image" else "text2video" }
            add(CreationEngine.modelDisplayName(DEFAULT_CONTRACT, task, shot.model))
        }
        shot.duration?.let { add("$it 秒") }
        if (shot.mediaType == "image" && shot.generateNum > 1) add("${shot.generateNum} 张")
        if (output.isNotBlank()) add(output)
    }
}
