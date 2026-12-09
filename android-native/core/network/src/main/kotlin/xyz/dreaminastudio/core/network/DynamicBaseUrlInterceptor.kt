package xyz.dreaminastudio.core.network

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Interceptor
import okhttp3.Response

/**
 * Rewrites placeholder Retrofit requests targeting https://dreamina.local/...
 * to the currently configured upstream ServerConfigStore URL + API prefix.
 */
class DynamicBaseUrlInterceptor(
    private val serverConfigStore: ServerConfigStore,
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val originalRequest = chain.request()
        val originalUrl = originalRequest.url
        if (originalUrl.host != PLACEHOLDER_HOST) {
            return chain.proceed(originalRequest)
        }

        val config = serverConfigStore.currentConfig
        val targetBase = config.apiBaseUrl.toHttpUrl()

        val builder = originalUrl.newBuilder()
            .scheme(targetBase.scheme)
            .host(targetBase.host)
            .port(targetBase.port)

        // Replace placeholder path with targetBase path segments + original relative segments.
        val originalSegments = originalUrl.encodedPathSegments.filter { it.isNotEmpty() }
        val baseSegments = targetBase.encodedPathSegments.filter { it.isNotEmpty() }

        val combinedPath = buildString {
            for (seg in baseSegments) {
                append('/').append(seg)
            }
            for (seg in originalSegments) {
                append('/').append(seg)
            }
            if (isEmpty()) {
                append('/')
            }
        }
        builder.encodedPath(combinedPath)

        val rewrittenRequest = originalRequest.newBuilder()
            .url(builder.build())
            .build()
        return chain.proceed(rewrittenRequest)
    }

    companion object {
        const val PLACEHOLDER_HOST = "dreamina.local"
        const val PLACEHOLDER_BASE_URL = "https://$PLACEHOLDER_HOST/"
    }
}
