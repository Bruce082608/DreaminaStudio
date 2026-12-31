package xyz.dreaminastudio.core.network

/** Invalidate in-flight work and clear its observable state under the same lock. */
internal class AccountState {
    @Volatile private var current = Any()

    inner class Session {
        private val owner = current

        fun checkCurrent() {
            check(owner === current) { "登录会话已变更，请刷新重试" }
        }

        fun publish(update: () -> Unit) = synchronized(this@AccountState) {
            checkCurrent()
            update()
        }

        fun ifCurrent(update: () -> Unit) = synchronized(this@AccountState) {
            if (owner === current) update()
        }

        suspend fun <T> call(request: suspend Session.() -> T): Result<T> = safeApiCall {
            checkCurrent()
            request().also { checkCurrent() }
        }
    }

    suspend fun <T> call(request: suspend Session.() -> T): Result<T> = Session().call(request)

    @Synchronized
    fun reset(clear: () -> Unit) {
        current = Any()
        clear()
    }
}
