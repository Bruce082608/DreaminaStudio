package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryAssetOrderPayload
import xyz.dreaminastudio.core.model.LibraryAssetRenamePayload
import xyz.dreaminastudio.core.model.LibraryCategory
import java.util.UUID

class AssetsRepository internal constructor(
    private val api: DreaminaApi,
    resolver: () -> ContentResolver,
) {
    constructor(context: Context, api: DreaminaApi) : this(api, context.applicationContext::getContentResolver)

    private val contentResolver: ContentResolver by lazy(resolver)
    private val state = AccountState()

    private val _assets = MutableStateFlow<List<LibraryAsset>>(emptyList())
    val assets: StateFlow<List<LibraryAsset>> = _assets.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    suspend fun refresh(): Result<List<LibraryAsset>> = state.call {
        publish { _isRefreshing.value = true }
        try {
            val remote = api.getLibraryAssets()
            publish { _assets.value = remote }
            remote
        } finally {
            ifCurrent { _isRefreshing.value = false }
        }
    }

    suspend fun uploadAsset(
        uri: Uri,
        category: LibraryCategory = LibraryCategory.CHARACTER,
        idempotencyKey: String? = UUID.randomUUID().toString(),
        onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): Result<LibraryAsset> = state.call {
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
        checkCurrent()
        val created = api.uploadLibraryAsset(
            image = imagePart,
            category = categoryBody,
            idempotencyKey = idempotencyKey,
        )
        publish {
            _assets.value = listOf(created) + _assets.value.filterNot { it.id == created.id }
        }
        created
    }

    suspend fun renameAsset(
        assetId: String,
        name: String,
    ): Result<LibraryAsset> = state.call {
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
    ): Result<LibraryAsset> = state.call {
        val updated = api.updateLibraryAsset(
            assetId = assetId,
            payload = LibraryAssetRenamePayload(category = category),
        )
        // Moving across categories places the asset at the top of its target category on the server.
        checkCurrent()
        val refreshed = runCatching { api.getLibraryAssets() }.getOrNull()
        publish {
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
    ): Result<List<LibraryAsset>> = state.call {
        val updated = api.reorderLibraryAssets(
            LibraryAssetOrderPayload(category = category, ids = orderedIds),
        )
        publish {
            _assets.value = updated
        }
        updated
    }

    suspend fun deleteAsset(assetId: String): Result<Unit> = state.call {
        val response = api.deleteLibraryAsset(assetId)
        response.toUnitResult().getOrThrow()
        publish {
            _assets.value = _assets.value.filterNot { it.id == assetId }
        }
    }

    fun clear() = state.reset {
        _assets.value = emptyList()
        _isRefreshing.value = false
    }

    private fun AccountState.Session.replaceAsset(updated: LibraryAsset) {
        publish {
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
