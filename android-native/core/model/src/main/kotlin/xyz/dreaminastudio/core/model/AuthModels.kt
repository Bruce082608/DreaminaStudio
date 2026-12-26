package xyz.dreaminastudio.core.model

import kotlinx.serialization.Serializable

@Serializable
data class AuthPayload(
    val email: String,
    val password: String,
    val totpCode: String? = null,
)

@Serializable
data class RegisterPayload(
    val name: String,
    val email: String,
    val password: String,
    val challengeId: String,
    val verificationCode: String,
)

@Serializable
data class PasswordResetPayload(
    val email: String,
    val newPassword: String,
    val challengeId: String,
    val verificationCode: String,
)

@Serializable
data class EmailVerificationRequest(
    val email: String,
)

@Serializable
data class EmailVerificationResponse(
    val challengeId: String,
    val expiresIn: Int,
    val retryAfter: Int,
    val message: String = "",
)

@Serializable
data class PublicUser(
    val id: String,
    val name: String,
    val email: String,
    val role: String = "user",
    val status: String = "active",
    val creditBalance: Int = 0,
    val rechargeCount: Int = 0,
    val lifetimeRechargeCny: Double = 0.0,
    val createdAt: Double = 0.0,
    val emailVerifiedAt: Double? = null,
    val lastLoginAt: Double? = null,
    val lastActiveAt: Double? = null,
    val loginCount: Int = 0,
    val avatarUrl: String? = null,
    val avatarUpdatedAt: Double? = null,
    val totpEnabled: Boolean = false,
) {
    val isAdmin: Boolean
        get() = role in ADMIN_ROLES

    companion object {
        private val ADMIN_ROLES = setOf("admin", "super_admin")
    }
}

@Serializable
data class AuthResponse(
    val token: String,
    val user: PublicUser,
)

sealed interface SessionState {
    data object Loading : SessionState
    data object Unauthenticated : SessionState
    data class Authenticated(
        val token: String,
        val user: PublicUser,
        val offlineDegraded: Boolean = false,
    ) : SessionState
}

enum class ThemeMode(val storageValue: String, val label: String) {
    SYSTEM("system", "跟随系统"),
    LIGHT("light", "浅色"),
    DARK("dark", "深色");

    companion object {
        fun fromStorage(value: String?): ThemeMode =
            entries.firstOrNull { it.storageValue == value } ?: SYSTEM
    }
}
