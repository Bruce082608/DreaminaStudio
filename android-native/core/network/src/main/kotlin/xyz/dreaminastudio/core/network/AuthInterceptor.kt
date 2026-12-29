package xyz.dreaminastudio.core.network

import okhttp3.Interceptor
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Response

class AuthInterceptor(
    private val tokenStore: TokenStore,
    private val apiBaseUrl: () -> String,
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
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
        if (token.isNullOrBlank()) {
            return chain.proceed(original)
        }
        val authed = original.newBuilder()
            .header("Authorization", "Bearer $token")
            .build()
        return chain.proceed(authed)
    }
}
