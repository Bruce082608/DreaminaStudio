package xyz.dreaminastudio.app

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner

internal class SessionViewModels : ViewModel(), ViewModelStoreOwner {
    override val viewModelStore = ViewModelStore()
    private var activeLogin: Any? = null

    // Activity recreation and token refresh keep the same login. Signing out must
    // release draft references, observers and background jobs for every feature.
    fun select(login: Any?) {
        if (activeLogin === login) return
        viewModelStore.clear()
        activeLogin = login
    }

    override fun onCleared() {
        viewModelStore.clear()
    }
}
