package xyz.dreaminastudio.feature.director

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.MovieCreation
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Block
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.CheckCircleOutline
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.HourglassBottom
import androidx.compose.material.icons.rounded.PauseCircleOutline
import androidx.compose.material.icons.rounded.PlayCircleOutline
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.SmartToy
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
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
import kotlinx.coroutines.delay
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaGlassCard
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaLiveProgressBar
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerText
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.media.ZoomableImageViewer
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationEngine
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.StudioPlanShot
import xyz.dreaminastudio.core.model.StudioShotReference
import xyz.dreaminastudio.core.model.generationErrorForDisplay
import kotlin.math.roundToInt

private val ACTIVE_STATUSES = setOf("queued", "generating", "reconciling")
private val DEFAULT_CONTRACT = CreationContract()

private val PLAN_STATUS_META: Map<String, Pair<String, BadgeTone>> = mapOf(
    "pending" to ("待确认" to BadgeTone.Warm),
    "running" to ("生成中" to BadgeTone.Brand),
    "partial" to ("已暂停" to BadgeTone.Warm),
    "completed" to ("已完成" to BadgeTone.Success),
    "failed" to ("失败" to BadgeTone.Danger),
    "dismissed" to ("已取消" to BadgeTone.Neutral),
    "superseded" to ("已被新方案替换" to BadgeTone.Neutral),
)

private val CHANGE_STATUS_META: Map<String, Pair<String, BadgeTone>> = mapOf(
    "pending" to ("待确认" to BadgeTone.Warm),
    "running" to ("处理中" to BadgeTone.Brand),
    "completed" to ("已完成" to BadgeTone.Success),
    "partial" to ("部分完成" to BadgeTone.Warm),
    "failed" to ("失败" to BadgeTone.Danger),
    "dismissed" to ("已取消" to BadgeTone.Neutral),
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
    val (statusLabel, statusTone) = when {
        view.awaitingRetryFollowup -> "导演跟进中" to BadgeTone.Brand
        view.awaitingDelivery -> "已生成，待交付" to BadgeTone.Success
        else -> PLAN_STATUS_META[view.status] ?: ("待确认" to BadgeTone.Warm)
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

    val cardShape = RoundedCornerShape(20.dp)
    val glowAccent = when (view.status) {
        "running" -> colors.brand
        "pending", "partial" -> colors.warm
        "completed" -> colors.success
        else -> null
    }
    val glowModifier = if (view.status == "running" || view.status == "pending" || view.status == "partial") {
        val accent = glowAccent ?: colors.brand
        Modifier
            .shadow(
                elevation = if (colors.isDark) 14.dp else 10.dp,
                shape = cardShape,
                ambientColor = accent.copy(alpha = 0.16f),
                spotColor = accent.copy(alpha = 0.28f),
                clip = false,
            )
            .border(
                width = 1.25.dp,
                brush = Brush.verticalGradient(
                    colors = listOf(accent.copy(alpha = 0.65f), accent.copy(alpha = 0.22f)),
                ),
                shape = cardShape,
            )
    } else if (glowAccent != null) {
        Modifier.border(
            width = 1.dp,
            color = glowAccent.copy(alpha = 0.35f),
            shape = cardShape,
        )
    } else {
        Modifier
    }

    DreaminaGlassCard(
        modifier = modifier
            .fillMaxWidth()
            .then(glowModifier),
        shape = cardShape,
        containerColor = colors.glassSurface,
        contentPadding = PaddingValues(16.dp),
    ) {
        // Header
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                modifier = Modifier.size(36.dp),
                shape = RoundedCornerShape(10.dp),
                color = if (referencePhase) colors.warmSoft else colors.brandSoft,
                border = BorderStroke(1.dp, if (referencePhase) colors.warmLine else colors.brandLine),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = if (referencePhase) Icons.Outlined.Image else Icons.Outlined.MovieCreation,
                        contentDescription = null,
                        tint = if (referencePhase) colors.warmInk else colors.brandInk,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = headerMeta,
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
                Spacer(modifier = Modifier.height(1.dp))
                Text(
                    text = view.title.ifBlank { "分镜制作方案" },
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
            }

            if (view.status == "running") {
                Surface(
                    shape = CircleShape,
                    color = colors.brandSoft,
                    border = BorderStroke(1.dp, colors.brandLine),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(11.dp),
                            strokeWidth = 1.8.dp,
                            color = colors.brandInk,
                        )
                        DreaminaShimmerText(
                            text = statusLabel,
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            baseColor = colors.brandInk,
                            highlightColor = colors.ink,
                            active = true,
                        )
                    }
                }
            } else {
                DreaminaStatusBadge(text = statusLabel, tone = statusTone)
            }
        }

        if (view.summary.isNotBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            Text(
                text = view.summary,
                style = MaterialTheme.typography.bodySmall,
                color = colors.muted,
            )
        }

        // Plan parameters summary pills
        PlanParametersSection(view = view, videoShots = videoShots)

        if (referencePhase && decidable) {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = "出图后会自动挂到对应分镜。${view.videoShotCount ?: videoShots.size} 个视频镜头将单独确认。",
                tone = BadgeTone.Warm,
            )
        }

        // Mounted reference shots (from phase 1)
        if (view.referenceShots.isNotEmpty()) {
            Spacer(modifier = Modifier.height(12.dp))
            CollapsibleSectionHeader(
                title = "已生成并挂载 ${view.referenceShots.size} 张参考图",
                expanded = showMountedRefs,
                onToggle = { showMountedRefs = !showMountedRefs },
            )
            AnimatedVisibility(visible = showMountedRefs) {
                Column(
                    modifier = Modifier.padding(top = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    view.referenceShots.forEachIndexed { idx, shot ->
                        PlanShotCard(
                            shot = shot,
                            number = idx + 1,
                            serverConfig = serverConfig,
                            editable = false,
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
        }

        // Primary shots list
        if (shots.isNotEmpty()) {
            Spacer(modifier = Modifier.height(12.dp))
            if (referencePhase && view.status == "pending") {
                CollapsibleSectionHeader(
                    title = "查看本次生成的 ${shots.size} 张参考图",
                    expanded = showPrepShots,
                    onToggle = { showPrepShots = !showPrepShots },
                )
                AnimatedVisibility(visible = showPrepShots) {
                    Column(
                        modifier = Modifier.padding(top = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        shots.forEachIndexed { idx, shot ->
                            PlanShotCard(
                                shot = shot,
                                number = idx + 1,
                                serverConfig = serverConfig,
                                editable = openPlan,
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
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    shots.forEachIndexed { idx, shot ->
                        PlanShotCard(
                            shot = shot,
                            number = idx + 1,
                            serverConfig = serverConfig,
                            editable = openPlan,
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
        }

        // Phase 2 video shots preview during phase 1
        if (referencePhase && videoShots.isNotEmpty()) {
            Spacer(modifier = Modifier.height(14.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = colors.surfaceSubtle,
                border = BorderStroke(1.dp, colors.line),
            ) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Text(
                        text = "后续 ${videoShots.size} 个分镜 · 预计 ${formatDurationValue(view.videoDuration)} 秒",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = "视频预计 ${view.videoCredits ?: 0} 积分 · 整案预计 ${view.projectCredits ?: 0} 积分",
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.muted,
                    )
                    if (balanceKnown && view.projectCredits != null && balance < view.projectCredits!!) {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = "当前余额低于整案估价",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.warmInk,
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        videoShots.forEachIndexed { idx, shot ->
                            PlanShotCard(
                                shot = shot,
                                number = idx + 1,
                                serverConfig = serverConfig,
                                editable = openPlan,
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
            }
        }

        // Review-retries selector (when decidable and contains video shots)
        if (decidable && !referencePhase && videoShots.any { it.mediaType == "video" }) {
            Spacer(modifier = Modifier.height(12.dp))
            if (reviewDisabled) {
                ActionInfoNote(
                    text = "无审查模式下不启用自动画面审阅。",
                    tone = BadgeTone.Neutral,
                )
            } else {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            text = "抽帧审阅未通过时的自动重拍",
                            style = MaterialTheme.typography.labelLarge,
                            color = colors.ink,
                        )
                        Spacer(modifier = Modifier.height(8.dp))
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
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
                        Spacer(modifier = Modifier.height(6.dp))
                        Text(
                            text = if (view.autoFollow && reviewBudget > 0) {
                                "审阅重拍最多另需 $reviewBudget 积分，按实际重拍扣费"
                            } else if (!view.autoFollow) {
                                "开启下方「失败自动重提」后可启用自动审阅重拍"
                            } else {
                                "只检查明确可见的问题，无额外生成费用"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                }
            }
        }

        // Status / pause / running / completed banners
        if (view.status == "partial" && !view.awaitingRetryFollowup && !view.pauseReason.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = "已暂停：${view.pauseReason}",
                tone = BadgeTone.Warm,
                icon = Icons.Rounded.PauseCircleOutline,
            )
        }
        if (view.status == "running" && !view.awaitingDelivery && !view.awaitingRetryFollowup && submittedCount < shots.size) {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = "已提交 $submittedCount / ${shots.size} $itemLabel，其余将自动排队提交。",
                tone = BadgeTone.Brand,
                showSpinner = true,
                shimmerText = true,
            )
        }
        if (view.status == "running" && shots.isNotEmpty()) {
            val completedCount = shots.count { it.run?.status == "completed" || it.state == "succeeded" }
            val progressFraction = ((completedCount + submittedCount * 0.35f) / shots.size.coerceAtLeast(1)).coerceIn(0.06f, 1f)
            Spacer(modifier = Modifier.height(8.dp))
            DreaminaLiveProgressBar(
                progress = progressFraction,
                active = true,
                height = 5.dp,
            )
        }
        if (view.status == "completed") {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = if (view.delivered) {
                    "全部镜头已生成成功，AI 导演已在对话里交付。"
                } else {
                    "全部镜头已处理完毕，可在「任务」页查看结果。"
                },
                tone = BadgeTone.Success,
                icon = Icons.Rounded.CheckCircleOutline,
            )
        }

        // Auto-follow control
        FollowUpNoteSection(
            view = view,
            busy = busy,
            onToggleAutopilot = onToggleAutopilot,
        )

        if (!error.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = error,
                tone = BadgeTone.Danger,
                icon = Icons.Rounded.WarningAmber,
            )
        }

        // Footer credit summary & actions
        if (decidable) {
            Spacer(modifier = Modifier.height(14.dp))
            HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
            Spacer(modifier = Modifier.height(12.dp))

            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(
                        text = buildString {
                            append("本次")
                            append(if (view.status == "partial") "还需 " else "确认 ")
                            append("$remainingCredits 积分")
                            if (balanceKnown && !referencePhase) {
                                append(" · 余额 $balance 积分")
                            }
                        },
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.ink,
                    )
                    if (referencePhase && view.projectCredits != null) {
                        Text(
                            text = "整案预计 ${view.projectCredits} 积分" +
                                if (balanceKnown) " · 当前余额 $balance 积分" else "",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    } else if (!referencePhase && view.autoFollow && reviewBudget > 0) {
                        Text(
                            text = "审阅重拍最多另需 $reviewBudget 积分",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    DreaminaSecondaryButton(
                        text = "不用了",
                        onClick = onDismiss,
                        enabled = !busy,
                        modifier = Modifier.weight(0.36f),
                    )
                    DreaminaPrimaryButton(
                        text = if (view.status == "partial") continueLabel else "$approveLabel（$remainingCredits 积分）",
                        onClick = {
                            onApprove(
                                ActionApprovalPayload(
                                    phase = view.phase,
                                    expectedCredits = remainingCredits,
                                    expectedUpdatedAt = view.updatedAt,
                                    reviewRetries = if (referencePhase) null else if (!reviewDisabled && view.autoFollow) reviewRetries else 0,
                                ),
                            )
                        },
                        enabled = !busy && !shortOfCredits && view.canApprovePlan,
                        loading = busy,
                        modifier = Modifier.weight(0.64f),
                        leadingIcon = {
                            Icon(
                                imageVector = Icons.Rounded.AutoAwesome,
                                contentDescription = null,
                                modifier = Modifier.size(16.dp),
                            )
                        },
                    )
                }

                if (shortOfCredits) {
                    ActionInfoNote(
                        text = "积分不足，请先充值或让 AI 导演精简方案。",
                        tone = BadgeTone.Warm,
                        icon = Icons.Rounded.WarningAmber,
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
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

    Spacer(modifier = Modifier.height(10.dp))
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, colors.lineSoft),
    ) {
        Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                fields.forEach { (label, value) ->
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = colors.surface,
                        border = BorderStroke(1.dp, colors.line),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = label,
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.muted,
                            )
                            Text(
                                text = value,
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = colors.ink,
                            )
                        }
                    }
                }
            }

            if (distinctStyles.isNotEmpty()) {
                CollapsibleSectionHeader(
                    title = "查看画风原文",
                    expanded = showStyleText,
                    onToggle = { showStyleText = !showStyleText },
                )
                AnimatedVisibility(visible = showStyleText) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        distinctStyles.forEach { style ->
                            Text(
                                text = style,
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlanShotCard(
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

    val shotShape = RoundedCornerShape(16.dp)
    val shotAccent = when {
        isShotRunning -> colors.brand
        runStatus == "completed" -> colors.success
        runStatus == "failed" || shot.status == "failed" -> colors.danger
        else -> null
    }
    val shotBorderMod = if (isShotRunning) {
        Modifier
            .shadow(
                elevation = if (colors.isDark) 10.dp else 6.dp,
                shape = shotShape,
                ambientColor = colors.brand.copy(alpha = 0.14f),
                spotColor = colors.brand.copy(alpha = 0.24f),
                clip = false,
            )
            .border(
                width = 1.15.dp,
                brush = Brush.verticalGradient(
                    colors = listOf(colors.brand.copy(alpha = 0.60f), colors.brandLine.copy(alpha = 0.28f)),
                ),
                shape = shotShape,
            )
    } else if (shotAccent != null) {
        Modifier.border(
            width = 1.dp,
            color = shotAccent.copy(alpha = 0.38f),
            shape = shotShape,
        )
    } else {
        Modifier
    }

    DreaminaGlassCard(
        modifier = Modifier
            .fillMaxWidth()
            .then(shotBorderMod),
        shape = shotShape,
        containerColor = colors.glassSurfaceStrong,
        contentPadding = PaddingValues(12.dp),
    ) {
        Column(
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            // Shot header row
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                FilmReelIndexBadge(
                    number = number,
                    active = isShotRunning,
                )

                Column(modifier = Modifier.weight(1f)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = shot.title.ifBlank { "镜头 $number" },
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f, fill = false),
                        )
                        if (shot.attempt > 1) {
                            DreaminaStatusBadge(
                                text = "第 ${shot.attempt} 次",
                                tone = BadgeTone.Warm,
                            )
                        }
                    }
                    val meta = buildShotHeaderMeta(shot)
                    if (meta.isNotBlank()) {
                        Text(
                            text = meta,
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                Surface(
                    shape = CircleShape,
                    color = colors.warmSoft,
                    border = BorderStroke(1.dp, colors.warmLine),
                ) {
                    Text(
                        text = "${shot.credits} 积分",
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontWeight = FontWeight.SemiBold,
                            fontFeatureSettings = "tnum",
                        ),
                        color = colors.warmInk,
                    )
                }
            }

            // Composition / prompt preview
            if (previewLine.isNotBlank()) {
                Text(
                    text = previewLine,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.ink,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            // Quality review badge
            shot.quality?.let { quality ->
                val (qLabel, qTone) = when (quality.status) {
                    "passed" -> "抽帧审阅通过" to BadgeTone.Success
                    "rejected" -> "抽帧审阅未通过" to BadgeTone.Danger
                    else -> "待人工复核" to BadgeTone.Warm
                }
                val text = if (quality.reason.isNotBlank()) "$qLabel · ${quality.reason}" else qLabel
                ActionInfoNote(text = text, tone = qTone)
            }

            if (shot.attempt > 1 && !shot.retryReason.isNullOrBlank()) {
                Text(
                    text = "重试原因：${shot.retryReason}",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.warmInk,
                )
            }

            // Reference thumbnails strip
            if (shot.references.isNotEmpty()) {
                LazyRow(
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

            // Expandable details toggle
            CollapsibleSectionHeader(
                title = if (detailsExpanded) "收起详情" else "镜头详情",
                expanded = detailsExpanded,
                onToggle = { detailsExpanded = !detailsExpanded },
            )

            AnimatedVisibility(
                visible = detailsExpanded,
                enter = fadeIn() + expandVertically(),
                exit = fadeOut() + shrinkVertically(),
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val specs = buildDetailSpecs(shot)
                    if (specs.isNotEmpty()) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            specs.forEach { spec ->
                                Surface(
                                    shape = RoundedCornerShape(6.dp),
                                    color = colors.surfaceSubtle,
                                    border = BorderStroke(1.dp, colors.lineSoft),
                                ) {
                                    Text(
                                        text = spec,
                                        modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = colors.muted,
                                    )
                                }
                            }
                        }
                    }

                    if (shot.cut.isNotBlank()) {
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(8.dp),
                            color = colors.surfaceSubtle,
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "镜头衔接",
                                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.warmInk,
                                )
                                Text(
                                    text = shot.cut,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.ink,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }

                    // Full prompt box
                    if (shot.prompt.isNotBlank()) {
                        val isLongPrompt = shot.prompt.length > 160 || shot.prompt.count { it == '\n' } > 5
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(10.dp),
                            color = colors.surfaceSubtle,
                            border = BorderStroke(1.dp, colors.line),
                        ) {
                            Column(modifier = Modifier.padding(10.dp)) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        text = "完整提示词",
                                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                        color = colors.muted,
                                    )
                                    TextButton(
                                        onClick = {
                                            copyToClipboard(context, "镜头提示词", shot.prompt)
                                            copiedPrompt = true
                                        },
                                        modifier = Modifier.height(26.dp),
                                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
                                        colors = ButtonDefaults.textButtonColors(
                                            contentColor = if (copiedPrompt) colors.success else colors.brandInk,
                                        ),
                                    ) {
                                        Icon(
                                            imageVector = if (copiedPrompt) Icons.Rounded.Check else Icons.Rounded.ContentCopy,
                                            contentDescription = null,
                                            modifier = Modifier.size(12.dp),
                                        )
                                        Spacer(modifier = Modifier.width(4.dp))
                                        Text(
                                            text = if (copiedPrompt) "已复制" else "复制",
                                            style = MaterialTheme.typography.labelSmall,
                                        )
                                    }
                                }
                                Spacer(modifier = Modifier.height(4.dp))
                                Text(
                                    text = shot.prompt,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = colors.ink,
                                    maxLines = if (isLongPrompt && !promptExpanded) 6 else Int.MAX_VALUE,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                if (isLongPrompt) {
                                    Spacer(modifier = Modifier.height(4.dp))
                                    Text(
                                        text = if (promptExpanded) "收起" else "展开全文",
                                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                        color = colors.brandInk,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .clickable { promptExpanded = !promptExpanded }
                                            .padding(vertical = 2.dp),
                                    )
                                }
                            }
                        }
                    }

                    // Attempt history
                    if (shot.history.isNotEmpty()) {
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(10.dp),
                            color = colors.surfaceSubtle,
                        ) {
                            Column(
                                modifier = Modifier.padding(10.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(
                                    text = "之前的 ${shot.history.size} 次尝试",
                                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.muted,
                                )
                                shot.history.forEachIndexed { hIdx, item ->
                                    val attemptNo = item.attempt ?: (hIdx + 1)
                                    val outcome = OUTCOME_LABELS[item.outcome] ?: "未完成"
                                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Text(
                                            text = "第 $attemptNo 次 · $outcome",
                                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                            color = colors.ink,
                                        )
                                        if (!item.error.isNullOrBlank()) {
                                            Text(
                                                text = item.error!!,
                                                style = MaterialTheme.typography.labelSmall,
                                                color = colors.dangerInk,
                                            )
                                        }
                                        if (!item.reason.isNullOrBlank()) {
                                            Text(
                                                text = "调整原因：${item.reason}",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = colors.muted,
                                            )
                                        }
                                        if (item.prompt.isNotBlank()) {
                                            Text(
                                                text = item.prompt,
                                                style = MaterialTheme.typography.bodySmall,
                                                color = colors.muted,
                                                maxLines = 3,
                                                overflow = TextOverflow.Ellipsis,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            HorizontalDivider(thickness = 0.75.dp, color = colors.lineSoft)

            // Shot footer: status + action chips
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    if (isShotRunning) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(12.dp),
                            strokeWidth = 1.8.dp,
                            color = colors.brand,
                        )
                        DreaminaShimmerText(
                            text = statusText,
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                            baseColor = colors.brandInk,
                            highlightColor = colors.ink,
                            active = true,
                            maxLines = 2,
                        )
                    } else {
                        Text(
                            text = statusText,
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                            color = when {
                                runStatus == "completed" -> colors.success
                                runStatus == "failed" || shot.status == "failed" -> colors.dangerInk
                                else -> colors.muted
                            },
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }

            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (editable) {
                    ShotActionChip(
                        label = "编辑",
                        icon = Icons.Outlined.Edit,
                        enabled = !busy && canEdit,
                        onClick = { onEditShot(shot) },
                    )
                }
                if (shot.mediaType == "video" && (editable || shot.takes.isNotEmpty())) {
                    val takesLabel = when {
                        shot.reselectTake -> "比较版本"
                        shot.takes.isNotEmpty() -> "试拍/构图 (${shot.takes.size})"
                        else -> "试拍/构图"
                    }
                    ShotActionChip(
                        label = takesLabel,
                        icon = Icons.Rounded.Tune,
                        enabled = !busy,
                        onClick = { onOpenTakes(shot) },
                    )
                }
                if (shot.run != null) {
                    ShotActionChip(
                        label = "打开结果",
                        icon = Icons.AutoMirrored.Rounded.OpenInNew,
                        enabled = true,
                        highlighted = shot.run?.status == "completed",
                        onClick = { onOpenRun(shot.preferredRunId ?: shot.run!!.id) },
                    )
                }
                if (editable) {
                    ShotActionChip(
                        label = "在创作台打开",
                        icon = Icons.Rounded.PlayCircleOutline,
                        enabled = canOpenDraft,
                        onClick = { onOpenShotInCreate(shot) },
                    )
                }
            }
        }
    }
}

@Composable
private fun ShotActionChip(
    label: String,
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    enabled: Boolean,
    highlighted: Boolean = false,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier.tactilePress(enabled = enabled),
        shape = RoundedCornerShape(8.dp),
        color = when {
            !enabled -> colors.surfaceSubtle
            highlighted -> colors.brandSoft
            else -> colors.surface
        },
        border = BorderStroke(
            width = 1.dp,
            color = when {
                !enabled -> colors.lineSoft
                highlighted -> colors.brandLine
                else -> colors.line
            },
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(13.dp),
                tint = when {
                    !enabled -> colors.faint
                    highlighted -> colors.brandInk
                    else -> colors.ink
                },
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                color = when {
                    !enabled -> colors.faint
                    highlighted -> colors.brandInk
                    else -> colors.ink
                },
            )
        }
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

    if (reference.pending) {
        Surface(
            shape = RoundedCornerShape(10.dp),
            color = colors.warmSoft,
            border = BorderStroke(1.dp, colors.warmLine),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 9.dp, vertical = 7.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.HourglassBottom,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = colors.warmInk,
                )
                Text(
                    text = if (frameLabel != null) "${frameLabel}待生成" else "待生成 · ${reference.name}",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.warmInk,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        return
    }

    val thumbUrl = remember(reference.id, serverConfig) {
        serverConfig.resolveUrl("/agent/uploads/${reference.id}/thumb")
    }
    val fullUrl = remember(reference.id, serverConfig) {
        serverConfig.resolveUrl("/agent/uploads/${reference.id}")
    }

    Surface(
        modifier = Modifier
            .width(74.dp)
            .tactilePress(enabled = reference.mediaType == "image")
            .clickable(enabled = reference.mediaType == "image") {
                if (fullUrl.isNotBlank()) onPreviewImage(fullUrl)
            },
        shape = RoundedCornerShape(10.dp),
        color = colors.surfaceSubtle,
        border = BorderStroke(1.dp, colors.line),
    ) {
        Column(modifier = Modifier.padding(4.dp)) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp)
                    .clip(RoundedCornerShape(7.dp))
                    .background(colors.surfaceSoft),
                contentAlignment = Alignment.Center,
            ) {
                if (reference.mediaType == "image" && thumbUrl.isNotBlank()) {
                    val req = remember(context, thumbUrl) {
                        ImageRequest.Builder(context)
                            .data(thumbUrl)
                            .crossfade(true)
                            .build()
                    }
                    SubcomposeAsyncImage(
                        model = req,
                        contentDescription = caption,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                        loading = {
                            DreaminaShimmerBox(modifier = Modifier.fillMaxSize())
                        },
                        error = {
                            Icon(
                                imageVector = Icons.Outlined.Image,
                                contentDescription = null,
                                tint = colors.muted,
                                modifier = Modifier.size(18.dp),
                            )
                        },
                    )
                } else {
                    Icon(
                        imageVector = when (reference.mediaType) {
                            "video" -> Icons.Rounded.Videocam
                            "audio" -> Icons.Rounded.GraphicEq
                            else -> Icons.Outlined.Image
                        },
                        contentDescription = null,
                        tint = colors.muted,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
            Spacer(modifier = Modifier.height(3.dp))
            Text(
                text = caption,
                style = MaterialTheme.typography.labelSmall,
                color = colors.muted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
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

    if (view.status == "pending") {
        Spacer(modifier = Modifier.height(12.dp))
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(12.dp),
            color = if (view.autoFollow) colors.brandSoft.copy(alpha = 0.6f) else colors.surfaceSubtle,
            border = BorderStroke(1.dp, if (view.autoFollow) colors.brandLine else colors.line),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "失败自动重提",
                        style = MaterialTheme.typography.labelLarge,
                        color = colors.ink,
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = view.retryPolicyNote(),
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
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
        return
    }

    if (view.status == "running" || view.status == "partial") {
        Spacer(modifier = Modifier.height(12.dp))
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(12.dp),
            color = if (view.autoFollow) colors.brandSoft else colors.surfaceSubtle,
            border = BorderStroke(1.dp, if (view.autoFollow) colors.brandLine else colors.line),
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.SmartToy,
                    contentDescription = null,
                    tint = if (view.autoFollow) colors.brandInk else colors.muted,
                    modifier = Modifier.size(16.dp),
                )
                Text(
                    text = view.retryPolicyNote(),
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.ink,
                    modifier = Modifier.weight(1f),
                )
                TextButton(
                    onClick = { onToggleAutopilot(!view.autoFollow) },
                    enabled = !busy,
                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                ) {
                    Text(
                        text = if (view.autoFollow) "停止自动重试" else "开启自动重试",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.brandInk,
                    )
                }
            }
        }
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
    val (statusLabel, statusTone) = CHANGE_STATUS_META[view.status] ?: ("待确认" to BadgeTone.Warm)
    val resultLabels = mapOf("cancelled" to "已取消", "deleted" to "已删除", "failed" to "未完成")

    val cardShape = RoundedCornerShape(20.dp)
    val glowColor = when {
        view.status == "running" -> colors.brand
        deleting && view.status == "pending" -> colors.danger
        view.status == "pending" -> colors.warm
        else -> null
    }
    val glowModifier = if (glowColor != null) {
        Modifier
            .shadow(
                elevation = if (colors.isDark) 12.dp else 8.dp,
                shape = cardShape,
                ambientColor = glowColor.copy(alpha = 0.14f),
                spotColor = glowColor.copy(alpha = 0.24f),
                clip = false,
            )
            .border(
                width = 1.2.dp,
                brush = Brush.verticalGradient(
                    listOf(glowColor.copy(alpha = 0.60f), glowColor.copy(alpha = 0.20f)),
                ),
                shape = cardShape,
            )
    } else {
        Modifier
    }

    DreaminaGlassCard(
        modifier = modifier
            .fillMaxWidth()
            .then(glowModifier),
        shape = cardShape,
        containerColor = colors.glassSurface,
        contentPadding = PaddingValues(16.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                modifier = Modifier.size(34.dp),
                shape = RoundedCornerShape(10.dp),
                color = if (deleting) colors.dangerSoft else colors.warmSoft,
                border = BorderStroke(1.dp, if (deleting) colors.dangerLine else colors.warmLine),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = if (deleting) Icons.Outlined.DeleteOutline else Icons.Rounded.Block,
                        contentDescription = null,
                        tint = if (deleting) colors.dangerInk else colors.warmInk,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = if (deleting) "删除历史记录" else "取消排队任务",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.muted,
                )
                Text(
                    text = "${view.runs.size} 个任务",
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.ink,
                )
            }

            DreaminaStatusBadge(text = statusLabel, tone = statusTone)
        }

        if (view.runs.isNotEmpty()) {
            Spacer(modifier = Modifier.height(10.dp))
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                view.runs.forEach { run ->
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(10.dp),
                        color = colors.surfaceSubtle,
                        border = BorderStroke(1.dp, colors.lineSoft),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = run.idea.ifBlank { if (view.status == "pending") "未命名任务" else run.runId },
                                    style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                                    color = colors.ink,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                if (view.status == "pending") {
                                    Text(
                                        text = run.runId,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = colors.ink,
                                    )
                                }
                                val statusPart = run.result?.let { resultLabels[it] } ?: run.status?.let { RUN_STATUS_LABELS[it] ?: it }
                                val meta = listOfNotNull(
                                    run.taskLabel.takeIf { it.isNotBlank() },
                                    statusPart,
                                ).joinToString(" · ")
                                val error = generationErrorForDisplay(run.error)
                                if (meta.isNotBlank() || error != null) {
                                    Text(
                                        text = meta + if (error != null) "：$error" else "",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = if (error != null) colors.dangerInk else colors.muted,
                                    )
                                }
                            }
                            if (run.result != "deleted" && !run.status.isNullOrBlank()) {
                                TextButton(
                                    onClick = { onOpenRun(run.runId) },
                                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 2.dp),
                                ) {
                                    Icon(
                                        imageVector = Icons.AutoMirrored.Rounded.OpenInNew,
                                        contentDescription = "打开任务 ${run.runId}",
                                        modifier = Modifier.size(14.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        if (deleting && view.status == "pending") {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = "删除后记录和生成结果都无法恢复。",
                tone = BadgeTone.Warm,
                icon = Icons.Rounded.WarningAmber,
            )
        }

        if (!error.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(10.dp))
            ActionInfoNote(
                text = error,
                tone = BadgeTone.Danger,
                icon = Icons.Rounded.WarningAmber,
            )
        }

        if (view.status == "pending") {
            Spacer(modifier = Modifier.height(12.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                DreaminaSecondaryButton(
                    text = "不用了",
                    onClick = onDismiss,
                    enabled = !busy,
                    modifier = Modifier.weight(0.4f),
                )
                DreaminaPrimaryButton(
                    text = if (deleting) "确认删除" else "确认取消",
                    onClick = onApprove,
                    enabled = !busy,
                    loading = busy,
                    modifier = Modifier.weight(0.6f),
                    leadingIcon = {
                        Icon(
                            imageVector = if (deleting) Icons.Outlined.DeleteOutline else Icons.Rounded.Block,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    },
                )
            }
        }
    }
}

@Composable
private fun CollapsibleSectionHeader(
    title: String,
    expanded: Boolean,
    onToggle: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .clickable(onClick = onToggle)
            .padding(vertical = 4.dp, horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
            color = colors.brandInk,
        )
        Icon(
            imageVector = if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
            contentDescription = if (expanded) "收起" else "展开",
            tint = colors.brandInk,
            modifier = Modifier.size(18.dp),
        )
    }
}

@Composable
private fun FilmReelIndexBadge(
    number: Int,
    active: Boolean,
) {
    val colors = DreaminaTheme.colors
    val bgColor = if (active) colors.brandSoft else colors.ink
    val fgColor = if (active) colors.brandInk else colors.onInk
    val borderColor = if (active) colors.brandLine else Color.Transparent

    Surface(
        shape = RoundedCornerShape(9.dp),
        color = bgColor,
        contentColor = fgColor,
        border = BorderStroke(1.dp, borderColor),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 5.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            FilmPerforationColumn(color = fgColor.copy(alpha = 0.55f))
            Text(
                text = number.toString().padStart(2, '0'),
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = FontWeight.Bold,
                    fontFeatureSettings = "tnum",
                ),
                color = fgColor,
            )
            FilmPerforationColumn(color = fgColor.copy(alpha = 0.55f))
        }
    }
}

@Composable
private fun FilmPerforationColumn(color: Color) {
    Canvas(modifier = Modifier.size(width = 2.dp, height = 11.dp)) {
        val r = size.width / 2f
        drawCircle(color = color, radius = r, center = Offset(r, r))
        drawCircle(color = color, radius = r, center = Offset(r, size.height - r))
    }
}

@Composable
internal fun ActionInfoNote(
    text: String,
    tone: BadgeTone,
    icon: androidx.compose.ui.graphics.vector.ImageVector? = null,
    showSpinner: Boolean = false,
    shimmerText: Boolean = false,
) {
    val colors = DreaminaTheme.colors
    val (bg, fg, border) = when (tone) {
        BadgeTone.Neutral -> Triple(colors.surfaceSubtle, colors.muted, colors.line)
        BadgeTone.Brand -> Triple(colors.brandSoft, colors.brandInk, colors.brandLine)
        BadgeTone.Warm -> Triple(colors.warmSoft, colors.warmInk, colors.warmLine)
        BadgeTone.Danger -> Triple(colors.dangerSoft, colors.dangerInk, colors.dangerLine)
        BadgeTone.Success -> Triple(colors.successSoft, colors.success, colors.successLine)
    }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(10.dp),
        color = bg,
        border = BorderStroke(1.dp, border),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            if (showSpinner) {
                CircularProgressIndicator(
                    modifier = Modifier.size(14.dp),
                    strokeWidth = 2.dp,
                    color = fg,
                )
            } else if (icon != null) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = fg,
                    modifier = Modifier.size(15.dp),
                )
            }
            if (shimmerText) {
                DreaminaShimmerText(
                    text = text,
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                    baseColor = fg,
                    highlightColor = colors.ink,
                    active = true,
                    maxLines = 2,
                )
            } else {
                Text(
                    text = text,
                    style = MaterialTheme.typography.labelSmall,
                    color = fg,
                )
            }
        }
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
                    imageVector = Icons.Rounded.Close,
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
