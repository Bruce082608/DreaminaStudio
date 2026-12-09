package xyz.dreaminastudio.feature.assets

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryCategory
import xyz.dreaminastudio.core.model.ServerConfig
import xyz.dreaminastudio.core.network.ApiException
import xyz.dreaminastudio.core.network.AssetsRepository
import xyz.dreaminastudio.core.network.ServerConfigStore

data class AssetsUiState(
    val selectedCategory: LibraryCategory = LibraryCategory.CHARACTER,
    val allAssets: List<LibraryAsset> = emptyList(),
    val filteredAssets: List<LibraryAsset> = emptyList(),
    val isLoading: Boolean = false,
    val isUploading: Boolean = false,
    val busyAssetIds: Set<String> = emptySet(),
    val previewAsset: LibraryAsset? = null,
    val bannerMessage: String? = null,
    val errorMessage: String? = null,
)

class AssetsViewModel(
    private val assetsRepository: AssetsRepository,
    private val serverConfigStore: ServerConfigStore,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        AssetsUiState(
            allAssets = assetsRepository.assets.value,
            filteredAssets = AssetsOrdering.filterByCategory(
                assetsRepository.assets.value,
                LibraryCategory.CHARACTER,
            ),
        ),
    )
    val uiState: StateFlow<AssetsUiState> = _uiState.asStateFlow()

    val serverConfig: StateFlow<ServerConfig> = serverConfigStore.config

    init {
        viewModelScope.launch {
            assetsRepository.assets.collect { assets ->
                _uiState.update { current ->
                    current.copy(
                        allAssets = assets,
                        filteredAssets = AssetsOrdering.filterByCategory(
                            assets = assets,
                            category = current.selectedCategory,
                        ),
                        previewAsset = current.previewAsset?.let { preview ->
                            assets.find { it.id == preview.id }
                        },
                    )
                }
            }
        }
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            val result = assetsRepository.refresh()
            result.onFailure { err ->
                if (err is CancellationException) throw err
                _uiState.update {
                    it.copy(errorMessage = extractErrorMessage(err, "加载资产库失败"))
                }
            }
            _uiState.update { it.copy(isLoading = false) }
        }
    }

    fun selectCategory(category: LibraryCategory) {
        _uiState.update { current ->
            if (current.selectedCategory == category) {
                current
            } else {
                current.copy(
                    selectedCategory = category,
                    filteredAssets = AssetsOrdering.filterByCategory(
                        assets = current.allAssets,
                        category = category,
                    ),
                )
            }
        }
    }

    fun uploadImages(
        uris: List<Uri>,
        category: LibraryCategory = _uiState.value.selectedCategory,
    ) {
        if (uris.isEmpty()) return
        viewModelScope.launch {
            _uiState.update { it.copy(isUploading = true, errorMessage = null) }
            var successCount = 0
            var firstFailure: Throwable? = null
            for (uri in uris) {
                val result = assetsRepository.uploadAsset(uri = uri, category = category)
                result.onSuccess {
                    successCount += 1
                }.onFailure { err ->
                    if (err is CancellationException) throw err
                    if (firstFailure == null) {
                        firstFailure = err
                    }
                }
            }
            _uiState.update { current ->
                val banner = if (successCount > 0) {
                    "已上传 $successCount 项到「${category.label}」"
                } else {
                    current.bannerMessage
                }
                val error = firstFailure?.let {
                    extractErrorMessage(
                        it,
                        if (successCount > 0) "部分素材上传失败" else "上传素材失败",
                    )
                }
                current.copy(
                    selectedCategory = category,
                    filteredAssets = AssetsOrdering.filterByCategory(current.allAssets, category),
                    isUploading = false,
                    bannerMessage = banner,
                    errorMessage = error,
                )
            }
        }
    }

    fun renameAsset(
        assetId: String,
        newName: String,
    ) {
        val trimmed = newName.trim()
        if (trimmed.isEmpty()) {
            _uiState.update { it.copy(errorMessage = "素材名称不能为空") }
            return
        }
        if (assetId in _uiState.value.busyAssetIds) return

        viewModelScope.launch {
            markAssetBusy(assetId, busy = true)
            assetsRepository.renameAsset(assetId = assetId, name = trimmed)
                .onSuccess { updated ->
                    _uiState.update {
                        it.copy(
                            bannerMessage = "已重命名为「${updated.name}」",
                            errorMessage = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(err, "重命名失败"))
                    }
                }
            markAssetBusy(assetId, busy = false)
        }
    }

    fun moveToCategory(
        assetId: String,
        targetCategory: LibraryCategory,
    ) {
        val existing = _uiState.value.allAssets.find { it.id == assetId } ?: return
        if (existing.category == targetCategory) return
        if (assetId in _uiState.value.busyAssetIds) return

        viewModelScope.launch {
            markAssetBusy(assetId, busy = true)
            assetsRepository.moveCategory(assetId = assetId, category = targetCategory)
                .onSuccess {
                    _uiState.update {
                        it.copy(
                            bannerMessage = "已移至「${targetCategory.label}」",
                            errorMessage = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(err, "移动分类失败"))
                    }
                }
            markAssetBusy(assetId, busy = false)
        }
    }

    fun moveUp(assetId: String) {
        reorderByDelta(assetId = assetId, delta = -1)
    }

    fun moveDown(assetId: String) {
        reorderByDelta(assetId = assetId, delta = 1)
    }

    fun deleteAsset(assetId: String) {
        if (assetId in _uiState.value.busyAssetIds) return
        viewModelScope.launch {
            markAssetBusy(assetId, busy = true)
            assetsRepository.deleteAsset(assetId)
                .onSuccess {
                    _uiState.update { current ->
                        current.copy(
                            previewAsset = current.previewAsset?.takeUnless { it.id == assetId },
                            bannerMessage = "已删除素材",
                            errorMessage = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(err, "删除素材失败"))
                    }
                }
            markAssetBusy(assetId, busy = false)
        }
    }

    fun openPreview(asset: LibraryAsset) {
        _uiState.update { it.copy(previewAsset = asset) }
    }

    fun closePreview() {
        _uiState.update { it.copy(previewAsset = null) }
    }

    fun dismissBanner() {
        _uiState.update { it.copy(bannerMessage = null) }
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    private fun reorderByDelta(
        assetId: String,
        delta: Int,
    ) {
        val state = _uiState.value
        if (assetId in state.busyAssetIds) return
        val category = state.allAssets.find { it.id == assetId }?.category ?: state.selectedCategory
        val orderedIds = AssetsOrdering.computeMovedOrderIds(
            assets = state.allAssets,
            category = category,
            assetId = assetId,
            delta = delta,
        ) ?: return

        viewModelScope.launch {
            markAssetBusy(assetId, busy = true)
            assetsRepository.reorder(category = category, orderedIds = orderedIds)
                .onFailure { err ->
                    if (err is CancellationException) throw err
                    _uiState.update {
                        it.copy(errorMessage = extractErrorMessage(err, "调整排序失败"))
                    }
                }
            markAssetBusy(assetId, busy = false)
        }
    }

    private fun markAssetBusy(
        assetId: String,
        busy: Boolean,
    ) {
        _uiState.update { current ->
            val updatedIds = if (busy) {
                current.busyAssetIds + assetId
            } else {
                current.busyAssetIds - assetId
            }
            current.copy(busyAssetIds = updatedIds)
        }
    }

    private fun extractErrorMessage(
        error: Throwable,
        fallback: String,
    ): String = (error as? ApiException)?.error?.message?.takeIf { it.isNotBlank() }
        ?: error.message?.takeIf { it.isNotBlank() }
        ?: fallback

    companion object {
        fun factory(
            assetsRepository: AssetsRepository,
            serverConfigStore: ServerConfigStore,
        ): ViewModelProvider.Factory = object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T {
                if (modelClass.isAssignableFrom(AssetsViewModel::class.java)) {
                    return AssetsViewModel(
                        assetsRepository = assetsRepository,
                        serverConfigStore = serverConfigStore,
                    ) as T
                }
                throw IllegalArgumentException("Unknown ViewModel class: ${modelClass.name}")
            }
        }
    }
}
