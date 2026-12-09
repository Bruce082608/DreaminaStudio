package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryAssetOrderPayload
import xyz.dreaminastudio.core.model.LibraryAssetRenamePayload
import xyz.dreaminastudio.core.model.LibraryCategory
import java.util.UUID

class AssetsRepository(
    context: Context,
    private val api: DreaminaApi,
) {
    private val contentResolver: ContentResolver = context.applicationContext.contentResolver
    private val stateMutex = Mutex()

    private val _assets = MutableStateFlow<List<LibraryAsset>>(emptyList())
    val assets: StateFlow<List<LibraryAsset>> = _assets.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    suspend fun refresh(): Result<List<LibraryAsset>> {
        _isRefreshing.value = true
        return try {
            safeApiCall {
                val remote = api.getLibraryAssets()
                stateMutex.withLock {
                    _assets.value = remote
                }
                remote
            }
        } finally {
            _isRefreshing.value = false
        }
    }

    suspend fun uploadAsset(
        uri: Uri,
        category: LibraryCategory = LibraryCategory.CHARACTER,
        idempotencyKey: String? = UUID.randomUUID().toString(),
        onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): Result<LibraryAsset> = safeApiCall {
        val metadata = MediaUriResolver.readMetadata(contentResolver, uri, defaultPrefix = "asset")
        if (metadata.sizeBytes == 0L) {
            throw ApiException(ParsedApiError(statusCode = 400, message = "参考素材为空"))
        }
        val imagePart = MediaUriResolver.buildMultipartPart(
            contentResolver = contentResolver,
            uri = uri,
            fieldName = "image",
            metadata = metadata,
            onProgress = onProgress,
        )
        val categoryBody = category.raw.toRequestBody(TEXT_PLAIN_MEDIA_TYPE)
        val created = api.uploadLibraryAsset(
            image = imagePart,
            category = categoryBody,
            idempotencyKey = idempotencyKey,
        )
        stateMutex.withLock {
            _assets.value = listOf(created) + _assets.value.filterNot { it.id == created.id }
        }
        created
    }

    suspend fun renameAsset(
        assetId: String,
        name: String,
    ): Result<LibraryAsset> = safeApiCall {
        val updated = api.updateLibraryAsset(
            assetId = assetId,
            payload = LibraryAssetRenamePayload(name = name.trim()),
        )
        replaceAsset(updated)
        updated
    }

    suspend fun moveCategory(
        assetId: String,
        category: LibraryCategory,
    ): Result<LibraryAsset> = safeApiCall {
        val updated = api.updateLibraryAsset(
            assetId = assetId,
            payload = LibraryAssetRenamePayload(category = category),
        )
        // Moving across categories places the asset at the top of its target category on the server.
        val refreshed = runCatching { api.getLibraryAssets() }.getOrNull()
        stateMutex.withLock {
            if (refreshed != null) {
                _assets.value = refreshed
            } else {
                _assets.value = listOf(updated) + _assets.value.filterNot { it.id == updated.id }
            }
        }
        updated
    }

    suspend fun reorder(
        category: LibraryCategory,
        orderedIds: List<String>,
    ): Result<List<LibraryAsset>> = safeApiCall {
        val updated = api.reorderLibraryAssets(
            LibraryAssetOrderPayload(category = category, ids = orderedIds),
        )
        stateMutex.withLock {
            _assets.value = updated
        }
        updated
    }

    suspend fun deleteAsset(assetId: String): Result<Unit> = safeApiCall {
        val response = api.deleteLibraryAsset(assetId)
        response.toUnitResult().getOrThrow()
        stateMutex.withLock {
            _assets.value = _assets.value.filterNot { it.id == assetId }
        }
    }

    fun clear() {
        _assets.value = emptyList()
        _isRefreshing.value = false
    }

    private suspend fun replaceAsset(updated: LibraryAsset) {
        stateMutex.withLock {
            val current = _assets.value
            _assets.value = if (current.any { it.id == updated.id }) {
                current.map { if (it.id == updated.id) updated else it }
            } else {
                listOf(updated) + current
            }
        }
    }

    companion object {
        private val TEXT_PLAIN_MEDIA_TYPE = "text/plain".toMediaType()
    }
}
