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
    private val state = AccountState()
    private val _overview = MutableStateFlow<BillingOverview?>(null)
    val overview: StateFlow<BillingOverview?> = _overview.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    suspend fun refreshOverview(): Result<BillingOverview> = state.call {
        publish { _isRefreshing.value = true }
        try {
            val loaded = api.getBillingOverview()
            publish { _overview.value = loaded }
            loaded
        } finally {
            ifCurrent { _isRefreshing.value = false }
        }
    }

    suspend fun getPublicPackages(): Result<List<RechargePackage>> = safeApiCall {
        api.getPublicPackages()
    }

    suspend fun redeemCode(code: String): Result<RechargeCodeResult> = state.call {
        val result = api.redeemRechargeCode(RechargeCodeInput(code = code.trim()))
        publish { _overview.value = result.billing }
        result
    }

    suspend fun checkoutFirstTrial(): Result<FirstTrialCheckout> = state.call {
        api.checkoutFirstTrial()
    }

    fun clear() = state.reset {
        _overview.value = null
        _isRefreshing.value = false
    }
}
