package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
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
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.text.NumberFormat
import java.util.Locale
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaShotTemplates
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.ShotTemplateItem
import xyz.dreaminastudio.core.designsystem.StudioGroup
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPillButton
import xyz.dreaminastudio.core.designsystem.StudioRoundButton
import xyz.dreaminastudio.core.designsystem.StudioSectionTitle
import xyz.dreaminastudio.core.designsystem.StudioStepSlider
import xyz.dreaminastudio.core.model.CustomSizeLimit
import xyz.dreaminastudio.core.model.MediaKind
import xyz.dreaminastudio.core.model.OutputFolder

/** Everything that shapes the next result, on one sheet. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GenerationSettingsSheet(
    modeLabel: String,
    modelLabel: String?,
    ratioLabel: String?,
    resolutions: List<String>,
    resolution: String,
    durationRange: IntRange?,
    duration: Int,
    generateNumRange: IntRange?,
    generateNum: Int,
    folderLabel: String,
    costLabel: String,
    balance: Int,
    onOpenMode: () -> Unit,
    onOpenModel: () -> Unit,
    onOpenRatio: () -> Unit,
    onOpenFolder: () -> Unit,
    onSelectResolution: (String) -> Unit,
    onSelectDuration: (Int) -> Unit,
    onSelectNum: (Int) -> Unit,
    onDismiss: () -> Unit,
) {
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "生成参数") {
        Column(Modifier.heightIn(max = 640.dp).verticalScroll(rememberScrollState())) {
            StudioGroup {
                row("生成方式", value = modeLabel, onClick = onOpenMode)
                if (modelLabel != null) row("模型", value = modelLabel, onClick = onOpenModel)
                if (ratioLabel != null) row("画幅", value = ratioLabel, onClick = onOpenRatio)
                if (resolutions.size == 1) row("清晰度", value = resolutions.first().uppercase())
            }
            if (resolutions.size > 1) {
                StepSection("清晰度", resolutionDescription(resolution)) {
                    StudioStepSlider(resolutions, resolution, { it.uppercase() }, onSelectResolution)
                }
            }
            if (durationRange != null && durationRange.last > durationRange.first) {
                StepSection("时长", "可选 ${durationRange.first}–${durationRange.last} 秒") {
                    StudioStepSlider(durationRange.toList(), duration.coerceIn(durationRange), { "$it 秒" }, onSelectDuration)
                }
            }
            if (generateNumRange != null && generateNumRange.last > generateNumRange.first) {
                StepSection("数量", "一次最多 ${generateNumRange.last} 张") {
                    StudioStepSlider(generateNumRange.toList(), generateNum.coerceIn(generateNumRange), { "$it 张" }, onSelectNum)
                }
            }
            Spacer(Modifier.height(20.dp))
            StudioGroup {
                row("存放到", value = folderLabel, onClick = onOpenFolder)
                row("预计消耗", value = costLabel)
                row("积分余额", value = NumberFormat.getIntegerInstance(Locale.US).format(balance))
            }
        }
    }
}

@Composable
private fun StepSection(title: String, note: String, content: @Composable () -> Unit) {
    StudioSectionTitle(title, Modifier.padding(start = 13.dp, end = 13.dp, top = 10.dp)) {
        Text(note, style = MaterialTheme.typography.bodySmall, color = DreaminaTheme.colors.muted, maxLines = 1)
    }
    content()
}

/** 文生视频, 图生视频 and the rest, each with one line on what it does. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ModePickerSheet(
    mediaKind: MediaKind,
    selected: String,
    onSelect: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "生成方式") {
        StudioGroup {
            CreateDraftReducer.tasksForMediaKind(mediaKind).forEach { task ->
                row(
                    title = task.label,
                    subtitle = CreateDraftReducer.taskShortDescription(task.raw),
                    selected = task.raw == selected,
                    onClick = {
                        onSelect(task.raw)
                        onDismiss()
                    },
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TemplatePickerSheet(onSelect: (ShotTemplateItem) -> Unit, onDismiss: () -> Unit) {
    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "灵感模板") {
        StudioGroup {
            DreaminaShotTemplates.forEach { template ->
                row(
                    title = template.title,
                    subtitle = template.prompt,
                    leading = {
                        Image(
                            painterResource(template.imageRes), contentDescription = null, contentScale = ContentScale.Crop,
                            modifier = Modifier.size(52.dp).clip(MaterialTheme.shapes.small),
                        )
                    },
                    onClick = {
                        onSelect(template)
                        onDismiss()
                    },
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RatioPickerSheet(
    allowedRatios: List<String>,
    selectedRatio: String,
    customSizeAllowed: Boolean,
    customSizeLimit: CustomSizeLimit?,
    currentWidth: Int?,
    currentHeight: Int?,
    resolution: String,
    onSelectRatio: (String) -> Unit,
    onApplyCustomSize: (width: Int, height: Int) -> Unit,
    onClearCustomSize: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var useCustom by remember(currentWidth, currentHeight, customSizeAllowed) {
        mutableStateOf(customSizeAllowed && (currentWidth != null || currentHeight != null))
    }
    var widthText by remember(currentWidth) {
        mutableStateOf(currentWidth?.toString() ?: "")
    }
    var heightText by remember(currentHeight) {
        mutableStateOf(currentHeight?.toString() ?: "")
    }

    val parsedW = widthText.trim().toIntOrNull()
    val parsedH = heightText.trim().toIntOrNull()
    val customError = remember(parsedW, parsedH, customSizeLimit, useCustom, resolution) {
        if (!useCustom) return@remember null
        val limit = customSizeLimit
            ?: return@remember "当前分辨率 ${resolution.ifEmpty { "未指定" }} 不支持自定义宽高"
        if (parsedW == null || parsedH == null) {
            return@remember "请输入有效的正整数宽度和高度"
        }
        if (parsedW < limit.minSide || parsedW > limit.maxSide ||
            parsedH < limit.minSide || parsedH > limit.maxSide
        ) {
            return@remember "宽高需在 ${limit.minSide}–${limit.maxSide} px 之间"
        }
        if (parsedW.toLong() * parsedH.toLong() > limit.maxPixels) {
            val formattedMax = NumberFormat.getIntegerInstance(Locale.US).format(limit.maxPixels)
            return@remember "总像素不能超过 $formattedMax"
        }
        null
    }

    DreaminaBottomSheet(onDismissRequest = onDismiss, title = "画幅") {
        Column(Modifier.heightIn(max = 620.dp).verticalScroll(rememberScrollState())) {
            if (useCustom && customSizeAllowed) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    DreaminaTextField(
                        value = widthText,
                        onValueChange = { value -> widthText = value.filter { it.isDigit() }.take(5) },
                        label = "宽 (px)",
                        placeholder = "${customSizeLimit?.minSide ?: 1024}",
                        isError = customError != null,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(1f),
                    )
                    DreaminaTextField(
                        value = heightText,
                        onValueChange = { value -> heightText = value.filter { it.isDigit() }.take(5) },
                        label = "高 (px)",
                        placeholder = "${customSizeLimit?.minSide ?: 1024}",
                        isError = customError != null,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(1f),
                    )
                }
                if (customError != null) {
                    Text(
                        customError, modifier = Modifier.padding(start = 13.dp, top = 8.dp),
                        style = MaterialTheme.typography.bodySmall, color = colors.dangerInk,
                    )
                }
                StudioPillButton(
                    "使用这个尺寸",
                    {
                        if (parsedW != null && parsedH != null && customError == null) {
                            onApplyCustomSize(parsedW, parsedH)
                            onDismiss()
                        }
                    },
                    Modifier.fillMaxWidth().padding(top = 14.dp),
                    enabled = customError == null && parsedW != null && parsedH != null,
                )
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    allowedRatios.chunked(4).forEach { rowRatios ->
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            rowRatios.forEach { ratio ->
                                RatioTile(
                                    ratio = ratio,
                                    selected = ratio == selectedRatio && currentWidth == null && currentHeight == null,
                                    modifier = Modifier.weight(1f),
                                    onClick = {
                                        onSelectRatio(ratio)
                                        onDismiss()
                                    },
                                )
                            }
                            repeat(4 - rowRatios.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
            }
            if (customSizeAllowed && customSizeLimit != null) {
                Spacer(Modifier.height(20.dp))
                StudioGroup {
                    row(
                        "自定义宽高",
                        subtitle = "${resolution.uppercase()} 支持 ${customSizeLimit.minSide}–${customSizeLimit.maxSide} px",
                        trailing = {
                            Switch(
                                checked = useCustom,
                                onCheckedChange = { checked ->
                                    useCustom = checked
                                    if (!checked) {
                                        onClearCustomSize()
                                    } else if (widthText.isEmpty() && heightText.isEmpty()) {
                                        val fallback = customSizeLimit.minSide.coerceAtLeast(1024)
                                            .coerceAtMost(customSizeLimit.maxSide)
                                        widthText = fallback.toString()
                                        heightText = fallback.toString()
                                    }
                                },
                                colors = SwitchDefaults.colors(
                                    checkedThumbColor = colors.onBrand,
                                    checkedTrackColor = colors.brand,
                                ),
                            )
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun RatioTile(ratio: String, selected: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    val ink = if (selected) colors.onInk else colors.ink
    Surface(
        onClick = onClick,
        modifier = modifier.semantics { contentDescription = if (selected) "$ratio，已选" else ratio },
        shape = MaterialTheme.shapes.medium,
        color = if (selected) colors.ink else colors.card,
    ) {
        Column(
            Modifier.padding(vertical = 13.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            DreaminaRatioIcon(ratio = ratio, color = ink, size = 22.dp, strokeWidth = 1.4.dp)
            Text(ratio, style = MaterialTheme.typography.bodyMedium, color = ink)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FolderPickerSheet(
    folders: List<OutputFolder>,
    selectedFolderKey: String,
    unfiledKey: String,
    isLoading: Boolean,
    isCreating: Boolean,
    folderError: String?,
    onSelectFolder: (String) -> Unit,
    onCreateFolder: (String) -> Unit,
    onRefresh: () -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var newFolderName by remember { mutableStateOf("") }
    val normalizedSelected = if (selectedFolderKey == unfiledKey) "" else selectedFolderKey

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "存放到",
        action = {
            if (isLoading) {
                CircularProgressIndicator(Modifier.padding(13.dp).size(18.dp), strokeWidth = 2.dp, color = colors.muted)
            } else {
                StudioRoundButton(StudioIcons.Refresh, "刷新文件夹", onRefresh, container = colors.sheet)
            }
        },
    ) {
        Column(Modifier.heightIn(max = 620.dp).verticalScroll(rememberScrollState())) {
            StudioGroup {
                row(
                    "未归档", subtitle = "不放进文件夹", selected = normalizedSelected.isEmpty(),
                    onClick = {
                        onSelectFolder("")
                        onDismiss()
                    },
                )
                folders.filterNot { it.system && it.key == unfiledKey }.forEach { folder ->
                    row(
                        folder.name, subtitle = "${folder.runCount} 个作品", selected = normalizedSelected == folder.key,
                        onClick = {
                            onSelectFolder(folder.key)
                            onDismiss()
                        },
                    )
                }
            }
            StudioSectionTitle("新建文件夹", Modifier.padding(start = 13.dp, end = 13.dp, top = 10.dp))
            DreaminaTextField(
                value = newFolderName,
                onValueChange = { newFolderName = it },
                label = "名称",
                placeholder = "输入文件夹名称",
                enabled = !isCreating,
                isError = !folderError.isNullOrBlank(),
                supportingText = folderError,
                modifier = Modifier.fillMaxWidth(),
            )
            StudioPillButton(
                if (isCreating) "创建中…" else "新建",
                {
                    onCreateFolder(newFolderName.trim())
                    newFolderName = ""
                },
                Modifier.fillMaxWidth().padding(top = 10.dp),
                enabled = newFolderName.isNotBlank() && !isCreating,
            )
        }
    }
}

private fun resolutionDescription(resolution: String): String = when (resolution.lowercase(Locale.US)) {
    "480p" -> "标清，最快也最省积分"
    "720p" -> "高清，速度和画质均衡"
    "768p" -> "高清宽屏"
    "1080p" -> "全高清，细节更多"
    "1.5k" -> "比 1080P 更细"
    "2k" -> "超清，层次更丰富"
    "4k" -> "成片级细节"
    "8k" -> "最高倍率放大"
    else -> "标准输出"
}
