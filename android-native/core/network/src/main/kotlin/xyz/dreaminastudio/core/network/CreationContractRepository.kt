package xyz.dreaminastudio.core.network

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.supervisorScope
import kotlinx.coroutines.withContext
import xyz.dreaminastudio.core.model.ContractSource
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.CreationContractState

class CreationContractRepository(
    context: Context,
    private val api: DreaminaApi,
) {
    private val appContext = context.applicationContext
    private val prefs: SharedPreferences = appContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val _state = MutableStateFlow(loadInitialState())
    val state: StateFlow<CreationContractState> = _state.asStateFlow()

    private fun loadInitialState(): CreationContractState {
        val cachedJson = prefs.getString(KEY_CONTRACT_JSON, null)
        val cachedSyncedAt = prefs.getLong(KEY_SYNCED_AT, 0L).takeIf { it > 0L }
        if (!cachedJson.isNullOrBlank()) {
            try {
                val contract = DreaminaJson.instance.decodeFromString(
                    CreationContract.serializer(),
                    cachedJson,
                )
                return CreationContractState(
                    contract = contract,
                    source = ContractSource.CACHED,
                    syncedAtEpochMs = cachedSyncedAt,
                )
            } catch (_: Exception) {
                // Fall back to bundled asset.
            }
        }
        return CreationContractState(
            contract = loadBundledFallback(),
            source = ContractSource.BUNDLED,
        )
    }

    private fun loadBundledFallback(): CreationContract {
        val jsonText = appContext.assets.open(BUNDLED_ASSET_NAME)
            .bufferedReader(Charsets.UTF_8)
            .use { it.readText() }
        return DreaminaJson.instance.decodeFromString(CreationContract.serializer(), jsonText)
    }

    suspend fun syncContract(): Result<CreationContractState> = withContext(Dispatchers.IO) {
        try {
            supervisorScope {
                val contractDeferred = async { api.getCreationContract() }
                val availabilityDeferred = async { runCatching { api.getModelAvailability() }.getOrNull() }
                val pricingDeferred = async { runCatching { api.getPricing() }.getOrNull() }

                val contract = contractDeferred.await()
                val availability = availabilityDeferred.await()
                val pricing = pricingDeferred.await()
                val now = System.currentTimeMillis()

                val serialized = DreaminaJson.instance.encodeToString(
                    CreationContract.serializer(),
                    contract,
                )
                prefs.edit()
                    .putString(KEY_CONTRACT_JSON, serialized)
                    .putLong(KEY_SYNCED_AT, now)
                    .apply()

                val nextState = CreationContractState(
                    contract = contract,
                    source = ContractSource.REMOTE,
                    availability = availability ?: _state.value.availability,
                    pricing = pricing ?: _state.value.pricing,
                    syncedAtEpochMs = now,
                    lastSyncError = null,
                )
                _state.value = nextState
                Result.success(nextState)
            }
        } catch (throwable: Throwable) {
            val parsed = ApiErrorParser.parseThrowable(throwable)
            _state.value = _state.value.copy(lastSyncError = parsed.message)
            Result.failure(ApiException(parsed, throwable))
        }
    }

    companion object {
        private const val PREFS_NAME = "dreamina_creation_contract_cache"
        private const val KEY_CONTRACT_JSON = "contract_json"
        private const val KEY_SYNCED_AT = "synced_at_ms"
        private const val BUNDLED_ASSET_NAME = "creation_contract_fallback.json"
    }
}
