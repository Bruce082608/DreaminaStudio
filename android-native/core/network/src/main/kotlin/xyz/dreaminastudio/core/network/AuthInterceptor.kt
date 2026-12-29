package xyz.dreaminastudio.core.network

import java.io.IOException
import okhttp3.Call
import okhttp3.Interceptor
import okhttp3.Request
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Response

// Retrofit calls can spend time in the dispatcher before either interceptor runs.
// Hold an opaque login identity (never the token) across that queue and redirects.
class SessionCallFactory(
    private val delegate: Call.Factory,
    private val currentLogin: () -> Any,
) : Call.Factory {
    override fun newCall(request: Request): Call {
        val owner = RequestOwner(currentLogin)
        return delegate.newCall(request.newBuilder().tag(RequestOwner::class.java, owner).build())
    }
}

internal class RequestOwner(private val currentLogin: () -> Any) {
    private val owner = currentLogin()

    fun isCurrent() = owner === currentLogin()

    fun checkCurrent() {
        if (!isCurrent()) throw IOException("登录会话已变更，请重新确认操作")
    }
}

class AuthInterceptor(
    private val tokenStore: TokenStore,
    private val apiBaseUrl: () -> String,
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
        val owner = original.tag(RequestOwner::class.java)
        owner?.checkCurrent()
        // The image loader, video player and updater share this client with Retrofit.
        // Absolute media URLs can point outside the configured API.
        val base = apiBaseUrl().toHttpUrl()
        val target = original.url
        val prefix = base.encodedPath.trimEnd('/')
        if (target.scheme != base.scheme || target.host != base.host || target.port != base.port ||
            (target.encodedPath != prefix && !target.encodedPath.startsWith("$prefix/"))
        ) {
            return chain.proceed(original.newBuilder().removeHeader("Authorization").build())
        }
        if (original.header("Authorization") != null) return chain.proceed(original)
        val token = tokenStore.getToken()
        owner?.checkCurrent()
        if (token.isNullOrBlank()) {
            return chain.proceed(original)
        }
        val authed = original.newBuilder()
            .header("Authorization", "Bearer $token")
            .build()
        return chain.proceed(authed)
    }
}
