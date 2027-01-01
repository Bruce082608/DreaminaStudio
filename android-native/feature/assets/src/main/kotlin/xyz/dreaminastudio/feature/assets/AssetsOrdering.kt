package xyz.dreaminastudio.feature.assets

import java.util.Locale
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig

/**
 * Pure filtering, reordering, and URL/size formatting helpers for the asset library.
 */
object AssetsOrdering {

    fun filterByCategory(
        assets: List<LibraryAsset>,
        category: LibraryCategory,
    ): List<LibraryAsset> = assets.filter { it.category == category }

    fun moveUpIds(
        assets: List<LibraryAsset>,
        category: LibraryCategory,
        assetId: String,
    ): List<String>? = computeMovedOrderIds(
        assets = assets,
        category = category,
        assetId = assetId,
        delta = -1,
    )

    fun moveDownIds(
        assets: List<LibraryAsset>,
        category: LibraryCategory,
        assetId: String,
    ): List<String>? = computeMovedOrderIds(
        assets = assets,
        category = category,
        assetId = assetId,
        delta = 1,
    )

    fun computeMovedOrderIds(
        assets: List<LibraryAsset>,
        category: LibraryCategory,
        assetId: String,
        delta: Int,
    ): List<String>? {
        val ids = filterByCategory(assets, category).map { it.id }.toMutableList()
        val index = ids.indexOf(assetId)
        if (index < 0) return null
        val targetIndex = index + delta
        if (targetIndex !in ids.indices || targetIndex == index) return null
        val moved = ids[index]
        ids[index] = ids[targetIndex]
        ids[targetIndex] = moved
        return ids
    }

    fun resolveThumbnailUrl(
        asset: LibraryAsset,
        serverConfig: ServerConfig,
    ): String {
        val rawPath = asset.thumbUrl?.takeIf { it.isNotBlank() } ?: "/agent/uploads/${asset.id}"
        return serverConfig.resolveUrl(rawPath)
    }

    fun resolveFullImageUrl(
        asset: LibraryAsset,
        serverConfig: ServerConfig,
    ): String = serverConfig.resolveUrl("/agent/uploads/${asset.id}")

    fun formatByteSize(bytes: Long): String {
        if (bytes <= 0L) return "未知大小"
        if (bytes < 1024L) return "$bytes B"
        val kb = bytes / 1024.0
        if (kb < 1024.0) return String.format(Locale.US, "%.0f KB", kb)
        val mb = kb / 1024.0
        return String.format(Locale.US, "%.1f MB", mb)
    }
}
