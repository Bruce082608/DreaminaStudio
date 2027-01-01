package xyz.dreaminastudio.core.designsystem

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import coil3.compose.AsyncImage
import coil3.decode.DataSource
import coil3.request.ImageRequest
import coil3.request.crossfade

private enum class PictureState { LOADING, READY, FAILED }

/**
 * A picture from the server in a place of fixed size. It fades in when it arrives; one that is
 * already in memory, such as when scrolling back, is simply there.
 */
@Composable
fun StudioPicture(
    data: Any?,
    contentDescription: String?,
    modifier: Modifier = Modifier,
    contentScale: ContentScale = ContentScale.Crop,
    shimmer: Boolean = true,
    error: @Composable () -> Unit = {},
) {
    val context = LocalContext.current
    val motion = DreaminaTheme.motion
    val request = remember(context, data) { ImageRequest.Builder(context).data(data).crossfade(false).build() }
    var state by remember(data) { mutableStateOf(PictureState.LOADING) }
    var atOnce by remember(data) { mutableStateOf(false) }
    val seen = remember(data) { Animatable(0f) }
    var painter by remember(data) { mutableStateOf<Painter?>(null) }
    // Within reach of a full view that opens from here.
    val onScreen = LocalStudioHeroes.current.onScreen
    DisposableEffect(data, painter) {
        val shown = painter
        if (data != null && shown != null) onScreen[data] = shown
        onDispose { if (data != null && onScreen[data] === shown) onScreen.remove(data) }
    }
    LaunchedEffect(data, state) {
        if (state == PictureState.READY && !atOnce) seen.animateTo(1f, tween(260, easing = LinearOutSlowInEasing))
    }
    Box(modifier, contentAlignment = Alignment.Center) {
        if (shimmer && state == PictureState.LOADING) DreaminaShimmerBox(Modifier.fillMaxSize(), RectangleShape)
        AsyncImage(
            model = request,
            contentDescription = contentDescription,
            contentScale = contentScale,
            modifier = Modifier.fillMaxSize().graphicsLayer { alpha = if (atOnce || !motion.on) 1f else seen.value },
            onSuccess = {
                atOnce = it.result.dataSource == DataSource.MEMORY_CACHE
                painter = it.painter
                state = PictureState.READY
            },
            onError = { state = PictureState.FAILED },
        )
        if (state == PictureState.FAILED) error()
    }
}
