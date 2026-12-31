package xyz.dreaminastudio.core.media

import android.content.Context
import coil3.ImageLoader
import coil3.disk.DiskCache
import coil3.memory.MemoryCache
import coil3.network.okhttp.OkHttpNetworkFetcherFactory
import coil3.request.crossfade
import okhttp3.OkHttpClient
import okio.Path.Companion.toOkioPath
import java.io.File

/**
 * Builds the shared Coil 3 [ImageLoader] backed by the authenticated [OkHttpClient],
 * allowing `/thumbs/...`, `/outputs/...`, and `/agent/uploads/...` media to load with
 * session headers, 25% memory cache, and a 256 MB disk cache.
 */
object DreaminaImageLoaderFactory {

    private const val IMAGE_CACHE_DIR = "image_cache"
    private const val MAX_MEMORY_PERCENT = 0.25
    private const val MAX_DISK_CACHE_BYTES = 256L * 1024L * 1024L

    fun create(context: Context, okHttpClient: OkHttpClient): ImageLoader {
        val appContext = context.applicationContext
        val cacheDir = File(appContext.cacheDir, IMAGE_CACHE_DIR).apply { mkdirs() }

        return ImageLoader.Builder(appContext)
            .components {
                add(
                    OkHttpNetworkFetcherFactory(
                        callFactory = { okHttpClient },
                    ),
                )
            }
            .memoryCache {
                MemoryCache.Builder()
                    .maxSizePercent(appContext, MAX_MEMORY_PERCENT)
                    .build()
            }
            .diskCache {
                DiskCache.Builder()
                    .directory(cacheDir.toOkioPath())
                    .maxSizeBytes(MAX_DISK_CACHE_BYTES)
                    .build()
            }
            .crossfade(true)
            .build()
    }
}
