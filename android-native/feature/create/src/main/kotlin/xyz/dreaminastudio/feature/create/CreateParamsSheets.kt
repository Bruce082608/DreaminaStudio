package xyz.dreaminastudio.feature.create

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CreateNewFolder
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.FolderOff
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.BadgeTone
import xyz.dreaminastudio.core.designsystem.DreaminaBottomSheet
import xyz.dreaminastudio.core.designsystem.DreaminaPrimaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaRatioIcon
import xyz.dreaminastudio.core.designsystem.DreaminaSecondaryButton
import xyz.dreaminastudio.core.designsystem.DreaminaSelectablePill
import xyz.dreaminastudio.core.designsystem.DreaminaStatusBadge
import xyz.dreaminastudio.core.designsystem.DreaminaTextField
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.tactilePress
import xyz.dreaminastudio.core.model.CustomSizeLimit
import xyz.dreaminastudio.core.model.OutputFolder
import java.text.NumberFormat
import java.util.Locale
import kotlin.math.roundToInt

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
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

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "画面比例与尺寸",
        subtitle = if (customSizeAllowed) {
            "选择标准画幅或启用自定义像素宽高"
        } else {
            "选择最适合当前创作构图的画幅比例"
        },
    ) {
        if (customSizeAllowed && customSizeLimit != null) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = colors.surfaceSubtle,
                border = BorderStroke(1.dp, colors.lineSoft),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "自定义宽高 (px)",
                            style = MaterialTheme.typography.titleSmall,
                            color = colors.ink,
                        )
                        Text(
                            text = "${resolution.uppercase()} 支持 ${customSizeLimit.minSide}–${customSizeLimit.maxSide} px",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.muted,
                        )
                    }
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
                }
            }
            Spacer(modifier = Modifier.height(14.dp))
        }

        if (useCustom && customSizeAllowed) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                DreaminaTextField(
                    value = widthText,
                    onValueChange = { value -> widthText = value.filter { it.isDigit() }.take(5) },
                    label = "宽度 W (px)",
                    placeholder = "${customSizeLimit?.minSide ?: 1024}",
                    isError = customError != null,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.weight(1f),
                )
                DreaminaTextField(
                    value = heightText,
                    onValueChange = { value -> heightText = value.filter { it.isDigit() }.take(5) },
                    label = "高度 H (px)",
                    placeholder = "${customSizeLimit?.minSide ?: 1024}",
                    isError = customError != null,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.weight(1f),
                )
            }
            if (customError != null) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(
                    text = customError,
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.danger,
                )
            }
            Spacer(modifier = Modifier.height(16.dp))
            DreaminaPrimaryButton(
                text = "应用自定义尺寸",
                onClick = {
                    if (parsedW != null && parsedH != null && customError == null) {
                        onApplyCustomSize(parsedW, parsedH)
                        onDismiss()
                    }
                },
                enabled = customError == null && parsedW != null && parsedH != null,
                modifier = Modifier.fillMaxWidth(),
            )
        } else {
            FlowRow(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
                maxItemsInEachRow = 3,
            ) {
                allowedRatios.forEach { ratio ->
                    val selected = ratio == selectedRatio && currentWidth == null && currentHeight == null
                    Surface(
                        onClick = {
                            onSelectRatio(ratio)
                            onDismiss()
                        },
                        modifier = Modifier
                            .weight(1f, fill = true)
                            .tactilePress(),
                        shape = RoundedCornerShape(14.dp),
                        color = if (selected) colors.brandSoft else colors.surface,
                        border = BorderStroke(
                            width = if (selected) 1.5.dp else 1.dp,
                            color = if (selected) colors.brand else colors.line,
                        ),
                    ) {
                        Column(
                            modifier = Modifier.padding(vertical = 14.dp, horizontal = 10.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            DreaminaRatioIcon(
                                ratio = ratio,
                                color = if (selected) colors.brandInk else colors.ink,
                                size = 22.dp,
                                strokeWidth = 1.6.dp,
                            )
                            Text(
                                text = ratio,
                                style = MaterialTheme.typography.labelLarge.copy(
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                                color = if (selected) colors.brandInk else colors.ink,
                            )
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ResolutionPickerSheet(
    allowedResolutions: List<String>,
    selectedResolution: String,
    onSelectResolution: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "输出分辨率",
        subtitle = "更高分辨率细节更丰富，所需积分与耗时相对更高",
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            allowedResolutions.forEach { res ->
                val selected = res == selectedResolution
                Surface(
                    onClick = {
                        onSelectResolution(res)
                        onDismiss()
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .tactilePress(),
                    shape = RoundedCornerShape(14.dp),
                    color = if (selected) colors.brandSoft else colors.surface,
                    border = BorderStroke(
                        width = if (selected) 1.5.dp else 1.dp,
                        color = if (selected) colors.brand else colors.line,
                    ),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column {
                            Text(
                                text = res.uppercase(),
                                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = if (selected) colors.brandInk else colors.ink,
                            )
                            Text(
                                text = resolutionDescription(res),
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.muted,
                            )
                        }
                        if (selected) {
                            Surface(
                                modifier = Modifier.size(24.dp),
                                shape = CircleShape,
                                color = colors.brand,
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        imageVector = Icons.Rounded.Check,
                                        contentDescription = "已选中",
                                        modifier = Modifier.size(14.dp),
                                        tint = colors.onBrand,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun DurationPickerSheet(
    durationRange: IntRange,
    currentDuration: Int,
    onSelectDuration: (Int) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var sliderValue by remember(currentDuration, durationRange) {
        mutableIntStateOf(currentDuration.coerceIn(durationRange.first, durationRange.last))
    }
    val presets = remember(durationRange) {
        listOf(3, 4, 5, 6, 8, 10, 12, 15, 20, 30).filter { it in durationRange }
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "视频生成时长",
        subtitle = "当前模型支持 ${durationRange.first}–${durationRange.last} 秒精准控制",
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "目标时长",
                style = MaterialTheme.typography.titleSmall,
                color = colors.muted,
            )
            Text(
                text = "$sliderValue 秒",
                style = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
                color = colors.brandInk,
            )
        }

        if (durationRange.last > durationRange.first) {
            Spacer(modifier = Modifier.height(6.dp))
            Slider(
                value = sliderValue.toFloat(),
                onValueChange = { sliderValue = it.roundToInt().coerceIn(durationRange.first, durationRange.last) },
                valueRange = durationRange.first.toFloat()..durationRange.last.toFloat(),
                steps = (durationRange.last - durationRange.first - 1).coerceAtLeast(0),
                colors = SliderDefaults.colors(
                    thumbColor = colors.brand,
                    activeTrackColor = colors.brand,
                    inactiveTrackColor = colors.line,
                ),
            )
        }

        if (presets.isNotEmpty()) {
            Spacer(modifier = Modifier.height(8.dp))
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                presets.forEach { preset ->
                    DreaminaSelectablePill(
                        selected = sliderValue == preset,
                        label = "${preset}s",
                        onClick = { sliderValue = preset },
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(18.dp))
        DreaminaPrimaryButton(
            text = "确认 $sliderValue 秒",
            onClick = {
                onSelectDuration(sliderValue)
                onDismiss()
            },
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

@OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)
@Composable
fun GenerateNumPickerSheet(
    range: IntRange,
    currentNum: Int,
    onSelectNum: (Int) -> Unit,
    onDismiss: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    var count by remember(currentNum, range) {
        mutableIntStateOf(currentNum.coerceIn(range.first, range.last))
    }

    DreaminaBottomSheet(
        onDismissRequest = onDismiss,
        title = "单次生成张数",
        subtitle = "当前模型支持一次生成 ${range.first}–${range.last} 张变体构图",
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "生成数量",
                style = MaterialTheme.typography.titleSmall,
                color = colors.ink,
            )
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Surface(
                    onClick = { if (count > range.first) count -= 1 },
                    enabled = count > range.first,
                    modifier = Modifier.size(34.dp),
                    shape = CircleShape,
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Remove,
                            contentDescription = "减少",
                            modifier = Modifier.size(18.dp),
                            tint = if (count > range.first) colors.ink else colors.faint,
                        )
                    }
                }
                Text(
                    text = "$count 张",
                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = colors.brandInk,
                )
                Surface(
                    onClick = { if (count < range.last) count += 1 },
                    enabled = count < range.last,
                    modifier = Modifier.size(34.dp),
                    shape = CircleShape,
                    color = colors.surfaceSubtle,
                    border = BorderStroke(1.dp, colors.line),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Add,
                            contentDescription = "增加",
                            modifier = Modifier.size(18.dp),
                            tint = if (count < range.last) colors.ink else colors.faint,
                        )
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(14.dp))
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for (n in range) {
                DreaminaSelectablePill(
                    selected = count == n,
                    label = "$n 张",
                    onClick = { count = n },
                )
            }
        }

        Spacer(modifier = Modifier.height(18.dp))
        DreaminaPrimaryButton(
            text = "确认生成 $count 张",
            onClick = {
                onSelectNum(count)
                onDismiss()
            },
            modifier = Modifier.fillMaxWidth(),
        )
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
        title = "输出归档文件夹",
        subtitle = "将本次创作自动归入指定项目目录，方便后续整理检索",
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.Top,
        ) {
            DreaminaTextField(
                value = newFolderName,
                onValueChange = { newFolderName = it },
                label = "新建文件夹",
                placeholder = "输入项目名称…",
                enabled = !isCreating,
                isError = !folderError.isNullOrBlank(),
                supportingText = folderError,
                modifier = Modifier.weight(1f),
            )
            DreaminaSecondaryButton(
                text = if (isCreating) "创建中" else "新建",
                onClick = {
                    if (newFolderName.trim().isNotEmpty()) {
                        onCreateFolder(newFolderName.trim())
                        newFolderName = ""
                    }
                },
                enabled = newFolderName.trim().isNotEmpty() && !isCreating,
                loading = isCreating,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.CreateNewFolder,
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                },
                modifier = Modifier.padding(top = 6.dp),
            )
        }

        Spacer(modifier = Modifier.height(12.dp))
        HorizontalDivider(thickness = 1.dp, color = colors.lineSoft)
        Spacer(modifier = Modifier.height(10.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "选择目标目录",
                style = MaterialTheme.typography.labelLarge,
                color = colors.muted,
            )
            DreaminaSecondaryButton(
                text = if (isLoading) "刷新中" else "刷新",
                onClick = onRefresh,
                loading = isLoading,
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Outlined.Refresh,
                        contentDescription = null,
                        modifier = Modifier.size(15.dp),
                    )
                },
            )
        }

        Spacer(modifier = Modifier.height(10.dp))

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 300.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FolderRowCard(
                name = "未归档",
                subtitle = "默认暂存区",
                selected = normalizedSelected.isEmpty(),
                isSystem = true,
                onClick = {
                    onSelectFolder("")
                    onDismiss()
                },
            )

            folders.filterNot { it.system && it.key == unfiledKey }.forEach { folder ->
                FolderRowCard(
                    name = folder.name,
                    subtitle = "${folder.runCount} 个作品",
                    selected = normalizedSelected == folder.key,
                    isSystem = folder.system,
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
private fun FolderRowCard(
    name: String,
    subtitle: String,
    selected: Boolean,
    isSystem: Boolean,
    onClick: () -> Unit,
) {
    val colors = DreaminaTheme.colors
    Surface(
        onClick = onClick,
        modifier = Modifier
            .fillMaxWidth()
            .tactilePress(),
        shape = RoundedCornerShape(14.dp),
        color = if (selected) colors.brandSoft else colors.surface,
        border = BorderStroke(
            width = if (selected) 1.5.dp else 1.dp,
            color = if (selected) colors.brand else colors.line,
        ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.weight(1f),
            ) {
                Icon(
                    imageVector = if (isSystem) Icons.Outlined.FolderOff else Icons.Outlined.Folder,
                    contentDescription = null,
                    modifier = Modifier.size(20.dp),
                    tint = if (selected) colors.brandInk else colors.muted,
                )
                Column {
                    Text(
                        text = name,
                        style = MaterialTheme.typography.titleSmall,
                        color = if (selected) colors.brandInk else colors.ink,
                    )
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.muted,
                    )
                }
            }
            if (selected) {
                DreaminaStatusBadge(text = "当前", tone = BadgeTone.Brand)
            }
        }
    }
}

private fun resolutionDescription(resolution: String): String = when (resolution.lowercase(Locale.US)) {
    "480p" -> "轻量标清 · 极速生成与低积分消耗"
    "720p" -> "高清标准 · 速度与画面清晰度均衡"
    "768p" -> "高清晰度 · MiniMax 标准宽屏规格"
    "1080p" -> "全高清 · 细腻细节与影视级观感"
    "1.5k" -> "进阶超清 · 兼顾精细度与出图速度"
    "2k" -> "超清 2K · 锐利质感与丰富层次"
    "4k" -> "影院级 4K · 极致细节与商业成片规格"
    "8k" -> "极清 8K · 超高倍率无损放大"
    else -> "标准输出规格"
}
