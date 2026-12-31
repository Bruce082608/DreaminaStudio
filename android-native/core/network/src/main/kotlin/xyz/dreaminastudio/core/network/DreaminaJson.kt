package xyz.dreaminastudio.core.network

import kotlinx.serialization.json.Json

object DreaminaJson {
    val instance: Json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        coerceInputValues = true
        encodeDefaults = true
    }
}
