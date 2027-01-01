package xyz.dreaminastudio.core.media

import android.content.Context
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import androidx.media3.datasource.okhttp.OkHttpDataSource
import okhttp3.OkHttpClient
import java.io.File

/**
 * Thread-safe singleton provider for Media3's 256 MB video [SimpleCache] and
 * OkHttp-backed [CacheDataSource.Factory] so authenticated video streams cache cleanly.
 */
@OptIn(UnstableApi::class)
object MediaCacheProvider {

    private const val VIDEO_CACHE_DIR = "video_cache"
    private const val MAX_VIDEO_CACHE_BYTES = 256L * 1024L * 1024L

    @Volatile
    private var simpleCache: SimpleCache? = null

    fun getCache(context: Context): SimpleCache {
        val existing = simpleCache
        if (existing != null) return existing
        return synchronized(this) {
            simpleCache ?: run {
                val appContext = context.applicationContext
                val cacheDir = File(appContext.cacheDir, VIDEO_CACHE_DIR).apply { mkdirs() }
                val evictor = LeastRecentlyUsedCacheEvictor(MAX_VIDEO_CACHE_BYTES)
                val databaseProvider = StandaloneDatabaseProvider(appContext)
                SimpleCache(cacheDir, evictor, databaseProvider).also { created ->
                    simpleCache = created
                }
            }
        }
    }

    fun createDataSourceFactory(
        context: Context,
        okHttpClient: OkHttpClient,
    ): DataSource.Factory {
        val upstreamFactory = OkHttpDataSource.Factory(okHttpClient)
        return CacheDataSource.Factory()
            .setCache(getCache(context))
            .setUpstreamDataSourceFactory(upstreamFactory)
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)
    }
}
