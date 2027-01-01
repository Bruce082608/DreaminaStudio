package xyz.dreaminastudio.feature.assets

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.designsystem.StudioIcons
import xyz.dreaminastudio.core.designsystem.StudioPicture
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.ServerConfig

@Composable
internal fun AssetThumbnailImage(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    modifier: Modifier = Modifier,
) {
    val colors = DreaminaTheme.colors
    val thumbUrl = remember(asset.id, asset.thumbUrl, serverConfig) {
        AssetsOrdering.resolveThumbnailUrl(asset, serverConfig)
    }
    if (thumbUrl.isBlank()) {
        AssetImageFallback(modifier = modifier)
    } else {
        StudioPicture(thumbUrl, asset.name, modifier.background(colors.surfaceSubtle)) { AssetImageFallback(Modifier.fillMaxSize()) }
    }
}

@Composable
private fun AssetImageFallback(modifier: Modifier = Modifier) {
    val colors = DreaminaTheme.colors
    Box(
        modifier = modifier.background(colors.surfaceSubtle),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Icon(
                imageVector = StudioIcons.BrokenImage,
                contentDescription = null,
                tint = colors.faint,
                modifier = Modifier.size(24.dp),
            )
        }
    }
}
