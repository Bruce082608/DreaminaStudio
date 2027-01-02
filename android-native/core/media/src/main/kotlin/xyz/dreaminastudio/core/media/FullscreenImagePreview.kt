package xyz.dreaminastudio.core.media

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioMetrics
import xyz.dreaminastudio.core.designsystem.StudioStage

/** One picture over the whole screen, with a close button. */
@Composable
fun FullscreenImagePreviewDialog(
    url: String,
    onDismiss: () -> Unit,
) {
    StudioStage(
        onClosed = onDismiss,
        chrome = { stage ->
            DreaminaGlassIconButton(
                onClick = stage.close,
                modifier = Modifier.align(Alignment.TopStart).statusBarsPadding()
                    .padding(start = StudioMetrics.PageMargin, top = StudioMetrics.TopBarAbove),
            ) { Icon(StudioIcons.Close, contentDescription = "关闭预览", modifier = Modifier.size(20.dp)) }
        },
    ) { stage ->
        ZoomableImageViewer(
            url = url,
            contentDescription = "图片预览",
            modifier = Modifier.fillMaxSize(),
            onTap = stage.close,
            placeholder = stage.poster?.let { small -> { StagePoster(small) } },
        )
    }
}
