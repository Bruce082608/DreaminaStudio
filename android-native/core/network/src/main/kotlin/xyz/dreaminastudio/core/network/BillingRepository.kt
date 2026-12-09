package xyz.dreaminastudio.core.network

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import xyz.dreaminastudio.core.model.BillingOverview
import xyz.dreaminastudio.core.model.FirstTrialCheckout
import xyz.dreaminastudio.core.model.RechargeCodeInput
import xyz.dreaminastudio.core.model.RechargeCodeResult
import xyz.dreaminastudio.core.model.RechargePackage

class BillingRepository(
    private val api: DreaminaApi,
) {
    private val _overview = MutableStateFlow<BillingOverview?>(null)
    val overview: StateFlow<BillingOverview?> = _overview.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    suspend fun refreshOverview(): Result<BillingOverview> {
        _isRefreshing.value = true
        return try {
            safeApiCall {
                val loaded = api.getBillingOverview()
                _overview.value = loaded
                loaded
            }
        } finally {
            _isRefreshing.value = false
        }
    }

    suspend fun getPublicPackages(): Result<List<RechargePackage>> = safeApiCall {
        api.getPublicPackages()
    }

    suspend fun redeemCode(code: String): Result<RechargeCodeResult> = safeApiCall {
        val result = api.redeemRechargeCode(RechargeCodeInput(code = code.trim()))
        _overview.value = result.billing
        result
    }

    suspend fun checkoutFirstTrial(): Result<FirstTrialCheckout> = safeApiCall {
        api.checkoutFirstTrial()
    }

    fun clear() {
        _overview.value = null
        _isRefreshing.value = false
    }
}
