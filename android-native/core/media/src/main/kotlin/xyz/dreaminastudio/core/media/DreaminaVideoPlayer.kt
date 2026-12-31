package xyz.dreaminastudio.core.media

import android.graphics.Color as AndroidColor
import androidx.annotation.OptIn
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeOff
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Fullscreen
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Repeat
import androidx.compose.material.icons.rounded.RepeatOne
import androidx.compose.material.icons.rounded.Replay
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.delay
import okhttp3.OkHttpClient
import xyz.dreaminastudio.core.designsystem.DreaminaGlassIconButton
import xyz.dreaminastudio.core.designsystem.DreaminaTheme
import java.util.Locale

/**
 * Cinema-grade Media3 video player with hardware-accelerated [PlayerView],
 * cached OkHttp streaming via [MediaCacheProvider], lifecycle/pager awareness,
 * and glassmorphic auto-hiding transport controls.
 */
@OptIn(UnstableApi::class)
@Composable
fun DreaminaVideoPlayer(
    url: String,
    okHttpClient: OkHttpClient,
    isActivePage: Boolean = true,
    autoPlay: Boolean = true,
    modifier: Modifier = Modifier,
    onToggleFullscreen: (() -> Unit)? = null,
) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val colors = DreaminaTheme.colors

    val exoPlayer = remember(context, okHttpClient) {
        val dataSourceFactory = MediaCacheProvider.createDataSourceFactory(context, okHttpClient)
        ExoPlayer.Builder(context)
            .setMediaSourceFactory(DefaultMediaSourceFactory(dataSourceFactory))
            .build()
            .apply {
                repeatMode = Player.REPEAT_MODE_ONE
            }
    }

    var isPlaying by remember(url) { mutableStateOf(false) }
    var isBuffering by remember(url) { mutableStateOf(true) }
    var hasEnded by remember(url) { mutableStateOf(false) }
    var playbackError by remember(url) { mutableStateOf<String?>(null) }
    var durationMs by remember(url) { mutableLongStateOf(0L) }
    var currentPositionMs by remember(url) { mutableLongStateOf(0L) }

    var isMuted by remember { mutableStateOf(false) }
    var isLooping by remember { mutableStateOf(true) }
    var userPaused by remember(url) { mutableStateOf(false) }
    var controlsVisible by remember(url) { mutableStateOf(true) }
    var isScrubbing by remember { mutableStateOf(false) }
    var scrubPositionMs by remember { mutableLongStateOf(0L) }

    LaunchedEffect(exoPlayer, url) {
        playbackError = null
        hasEnded = false
        isBuffering = true
        currentPositionMs = 0L
        durationMs = 0L
        if (url.isBlank()) {
            playbackError = "视频地址无效"
            isBuffering = false
            return@LaunchedEffect
        }
        exoPlayer.setMediaItem(MediaItem.fromUri(url))
        exoPlayer.prepare()
        exoPlayer.playWhenReady = autoPlay && isActivePage && !userPaused
    }

    LaunchedEffect(exoPlayer, isActivePage, autoPlay, userPaused) {
        if (!isActivePage) {
            exoPlayer.pause()
        } else if (autoPlay && !userPaused && playbackError == null) {
            exoPlayer.play()
        }
    }

    LaunchedEffect(exoPlayer, isMuted) {
        exoPlayer.volume = if (isMuted) 0f else 1f
    }

    LaunchedEffect(exoPlayer, isLooping) {
        exoPlayer.repeatMode = if (isLooping) Player.REPEAT_MODE_ONE else Player.REPEAT_MODE_OFF
    }

    DisposableEffect(exoPlayer) {
        val listener = object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                isBuffering = playbackState == Player.STATE_BUFFERING
                hasEnded = playbackState == Player.STATE_ENDED
                val duration = exoPlayer.duration
                if (duration > 0L) {
                    durationMs = duration
                }
                if (!isScrubbing) {
                    currentPositionMs = exoPlayer.currentPosition.coerceAtLeast(0L)
                }
                if (playbackState == Player.STATE_ENDED) {
                    controlsVisible = true
                }
            }

            override fun onIsPlayingChanged(playing: Boolean) {
                isPlaying = playing
                if (!isScrubbing) {
                    currentPositionMs = exoPlayer.currentPosition.coerceAtLeast(0L)
                }
                val duration = exoPlayer.duration
                if (duration > 0L) {
                    durationMs = duration
                }
            }

            override fun onPlayerError(error: PlaybackException) {
                isBuffering = false
                isPlaying = false
                playbackError = error.localizedMessage?.takeIf { it.isNotBlank() }
                    ?: "视频加载失败，请检查网络连接"
                controlsVisible = true
            }
        }
        exoPlayer.addListener(listener)
        onDispose {
            exoPlayer.removeListener(listener)
            exoPlayer.release()
        }
    }

    DisposableEffect(lifecycleOwner, exoPlayer) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE || event == Lifecycle.Event.ON_STOP) {
                exoPlayer.pause()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    LaunchedEffect(exoPlayer, isPlaying, isScrubbing) {
        while (isPlaying && !isScrubbing) {
            currentPositionMs = exoPlayer.currentPosition.coerceAtLeast(0L)
            val duration = exoPlayer.duration
            if (duration > 0L) {
                durationMs = duration
            }
            delay(100L)
        }
    }

    LaunchedEffect(controlsVisible, isPlaying, isScrubbing, playbackError) {
        if (controlsVisible && isPlaying && !isScrubbing && playbackError == null) {
            delay(3000L)
            controlsVisible = false
        }
    }

    val togglePlayPause = {
        if (playbackError == null) {
            when {
                hasEnded -> {
                    userPaused = false
                    exoPlayer.seekTo(0L)
                    exoPlayer.play()
                    controlsVisible = true
                }
                exoPlayer.isPlaying -> {
                    userPaused = true
                    exoPlayer.pause()
                    controlsVisible = true
                }
                else -> {
                    userPaused = false
                    exoPlayer.play()
                    controlsVisible = true
                }
            }
        }
    }

    Box(
        modifier = modifier
            .background(colors.cinemaBg)
            .pointerInput(playbackError) {
                detectTapGestures(
                    onTap = {
                        if (playbackError == null) {
                            controlsVisible = !controlsVisible
                        }
                    },
                )
            },
        contentAlignment = Alignment.Center,
    ) {
        AndroidView(
            factory = { ctx ->
                PlayerView(ctx).apply {
                    player = exoPlayer
                    useController = false
                    resizeMode = AspectRatioFrameLayout.RESIZE_MODE_FIT
                    setShutterBackgroundColor(AndroidColor.parseColor("#09090B"))
                }
            },
            update = { view ->
                if (view.player !== exoPlayer) {
                    view.player = exoPlayer
                }
            },
            onRelease = { view ->
                view.player = null
            },
            modifier = Modifier.fillMaxSize(),
        )

        if (isBuffering && playbackError == null) {
            Surface(
                shape = CircleShape,
                color = colors.surfaceGlass,
                border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                modifier = Modifier.size(56.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(
                        color = colors.warm,
                        strokeWidth = 2.6.dp,
                        modifier = Modifier.size(26.dp),
                    )
                }
            }
        }

        AnimatedVisibility(
            visible = controlsVisible && playbackError == null,
            enter = fadeIn(animationSpec = tween(durationMillis = 180)),
            exit = fadeOut(animationSpec = tween(durationMillis = 240)),
            modifier = Modifier.fillMaxSize(),
        ) {
            Box(modifier = Modifier.fillMaxSize()) {
                // Top and bottom cinema gradient scrims for crisp contrast over bright frames.
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(110.dp)
                        .align(Alignment.TopCenter)
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    colors.scrimDark,
                                    Color.Transparent,
                                ),
                            ),
                        ),
                )
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(160.dp)
                        .align(Alignment.BottomCenter)
                        .background(
                            Brush.verticalGradient(
                                colors = listOf(
                                    Color.Transparent,
                                    colors.scrimDark.copy(alpha = 0.85f),
                                ),
                            ),
                        ),
                )

                // Center Play / Pause / Replay glass pill (hidden while buffering spinner is centered).
                if (!isBuffering) {
                    DreaminaGlassIconButton(
                        onClick = togglePlayPause,
                        size = 64.dp,
                        modifier = Modifier.align(Alignment.Center),
                    ) {
                        Icon(
                            imageVector = when {
                                hasEnded -> Icons.Rounded.Replay
                                isPlaying -> Icons.Rounded.Pause
                                else -> Icons.Rounded.PlayArrow
                            },
                            contentDescription = when {
                                hasEnded -> "重播"
                                isPlaying -> "暂停"
                                else -> "播放"
                            },
                            modifier = Modifier.size(32.dp),
                        )
                    }
                }

                // Bottom glassmorphic cinema control dock.
                Surface(
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 14.dp),
                    shape = RoundedCornerShape(18.dp),
                    color = colors.surfaceGlass,
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                ) {
                    val safeDuration = durationMs.coerceAtLeast(0L)
                    val displayPos = if (isScrubbing) scrubPositionMs else currentPositionMs
                    val clampedPos = displayPos.coerceIn(0L, safeDuration.coerceAtLeast(1L))

                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 14.dp, vertical = 8.dp),
                    ) {
                        Slider(
                            value = if (safeDuration > 0L) clampedPos.toFloat() else 0f,
                            onValueChange = { next ->
                                if (safeDuration > 0L) {
                                    isScrubbing = true
                                    scrubPositionMs = next.toLong().coerceIn(0L, safeDuration)
                                }
                            },
                            onValueChangeFinished = {
                                if (safeDuration > 0L) {
                                    val target = scrubPositionMs.coerceIn(0L, safeDuration)
                                    exoPlayer.seekTo(target)
                                    currentPositionMs = target
                                }
                                isScrubbing = false
                            },
                            valueRange = 0f..safeDuration.coerceAtLeast(1L).toFloat(),
                            enabled = safeDuration > 0L,
                            colors = SliderDefaults.colors(
                                thumbColor = Color.White,
                                activeTrackColor = colors.warm,
                                inactiveTrackColor = Color.White.copy(alpha = 0.24f),
                                disabledThumbColor = Color.White.copy(alpha = 0.4f),
                                disabledActiveTrackColor = Color.White.copy(alpha = 0.2f),
                                disabledInactiveTrackColor = Color.White.copy(alpha = 0.12f),
                            ),
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(28.dp),
                        )

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = "${formatTimecode(displayPos)} / ${formatTimecode(safeDuration)}",
                                style = MaterialTheme.typography.labelMedium.copy(
                                    fontFeatureSettings = "tnum",
                                    fontWeight = FontWeight.Medium,
                                ),
                                color = Color.White.copy(alpha = 0.92f),
                            )

                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                DreaminaGlassIconButton(
                                    onClick = { isMuted = !isMuted },
                                    size = 36.dp,
                                    contentColor = if (isMuted) colors.warm else Color.White,
                                ) {
                                    Icon(
                                        imageVector = if (isMuted) {
                                            Icons.AutoMirrored.Rounded.VolumeOff
                                        } else {
                                            Icons.AutoMirrored.Rounded.VolumeUp
                                        },
                                        contentDescription = if (isMuted) "取消静音" else "静音",
                                        modifier = Modifier.size(18.dp),
                                    )
                                }

                                DreaminaGlassIconButton(
                                    onClick = { isLooping = !isLooping },
                                    size = 36.dp,
                                    contentColor = if (isLooping) colors.warm else Color.White.copy(alpha = 0.72f),
                                ) {
                                    Icon(
                                        imageVector = if (isLooping) {
                                            Icons.Rounded.RepeatOne
                                        } else {
                                            Icons.Rounded.Repeat
                                        },
                                        contentDescription = if (isLooping) "单曲循环已开启" else "单曲循环已关闭",
                                        modifier = Modifier.size(18.dp),
                                    )
                                }

                                if (onToggleFullscreen != null) {
                                    DreaminaGlassIconButton(
                                        onClick = onToggleFullscreen,
                                        size = 36.dp,
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.Fullscreen,
                                            contentDescription = "全屏切换",
                                            modifier = Modifier.size(20.dp),
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        if (playbackError != null) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(colors.scrimDark),
                contentAlignment = Alignment.Center,
            ) {
                Surface(
                    shape = RoundedCornerShape(20.dp),
                    color = colors.surfaceGlass,
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
                    modifier = Modifier
                        .padding(horizontal = 28.dp)
                        .fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 22.dp, vertical = 22.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ErrorOutline,
                            contentDescription = null,
                            tint = colors.warm,
                            modifier = Modifier.size(34.dp),
                        )
                        Spacer(modifier = Modifier.height(10.dp))
                        Text(
                            text = "无法播放视频",
                            style = MaterialTheme.typography.titleMedium,
                            color = Color.White,
                            textAlign = TextAlign.Center,
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        Text(
                            text = playbackError ?: "视频加载失败，请重试",
                            style = MaterialTheme.typography.bodySmall,
                            color = Color.White.copy(alpha = 0.74f),
                            textAlign = TextAlign.Center,
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        val retryInteraction = remember { MutableInteractionSource() }
                        Surface(
                            shape = CircleShape,
                            color = Color.White,
                            modifier = Modifier
                                .clip(CircleShape)
                                .clickable(
                                    interactionSource = retryInteraction,
                                    indication = null,
                                ) {
                                    playbackError = null
                                    hasEnded = false
                                    userPaused = false
                                    isBuffering = true
                                    if (url.isNotBlank()) {
                                        exoPlayer.setMediaItem(MediaItem.fromUri(url))
                                        exoPlayer.prepare()
                                        if (isActivePage) {
                                            exoPlayer.play()
                                        }
                                    }
                                },
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 18.dp, vertical = 9.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.Refresh,
                                    contentDescription = null,
                                    tint = colors.cinemaBg,
                                    modifier = Modifier.size(16.dp),
                                )
                                Text(
                                    text = "重新加载",
                                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                                    color = colors.cinemaBg,
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun formatTimecode(millis: Long): String {
    val totalSeconds = (millis.coerceAtLeast(0L) / 1000L)
    val hours = totalSeconds / 3600L
    val minutes = (totalSeconds % 3600L) / 60L
    val seconds = totalSeconds % 60L
    return if (hours > 0L) {
        String.format(Locale.US, "%d:%02d:%02d", hours, minutes, seconds)
    } else {
        String.format(Locale.US, "%d:%02d", minutes, seconds)
    }
}
