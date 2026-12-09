package xyz.dreaminastudio.feature.assets

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BrokenImage
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.crossfade
import xyz.dreaminastudio.core.designsystem.DreaminaShimmerBox
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.ServerConfig

@Composable
internal fun AssetThumbnailImage(
    asset: LibraryAsset,
    serverConfig: ServerConfig,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val colors = DreaminaTheme.colors
    val thumbUrl = remember(asset.id, asset.thumbUrl, serverConfig) {
        AssetsOrdering.resolveThumbnailUrl(asset, serverConfig)
    }
    val imageRequest = remember(context, thumbUrl) {
        ImageRequest.Builder(context)
            .data(thumbUrl)
            .crossfade(true)
            .build()
    }

    if (thumbUrl.isBlank()) {
        AssetImageFallback(modifier = modifier)
    } else {
        SubcomposeAsyncImage(
            model = imageRequest,
            contentDescription = asset.name,
            contentScale = ContentScale.Crop,
            modifier = modifier.background(colors.surfaceSubtle),
            loading = {
                DreaminaShimmerBox(
                    modifier = Modifier.fillMaxSize(),
                    shape = RoundedCornerShape(0.dp),
                )
            },
            error = {
                AssetImageFallback(modifier = Modifier.fillMaxSize())
            },
            success = { state ->
                Image(
                    painter = state.painter,
                    contentDescription = asset.name,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            },
        )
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
                imageVector = Icons.Outlined.BrokenImage,
                contentDescription = null,
                tint = colors.faint,
                modifier = Modifier.size(24.dp),
            )
        }
    }
}
