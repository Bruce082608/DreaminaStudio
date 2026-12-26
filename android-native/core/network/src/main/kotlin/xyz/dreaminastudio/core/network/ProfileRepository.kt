package xyz.dreaminastudio.core.network

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate
import xyz.dreaminastudio.core.model.AccountUsage
import xyz.dreaminastudio.core.model.LoginEvent
import xyz.dreaminastudio.core.model.MfaSetupResponse
import xyz.dreaminastudio.core.model.MfaStatusResponse
import xyz.dreaminastudio.core.model.ProfileUpdatePayload
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.TotpConfirmPayload
import xyz.dreaminastudio.core.model.TotpDisablePayload

class ProfileRepository(
    context: Context,
    private val api: DreaminaApi,
    private val authRepository: AuthRepository,
) {
    private val contentResolver: ContentResolver = context.applicationContext.contentResolver

    suspend fun getAccountSettings(): Result<AccountSettings> = safeApiCall {
        api.getAccountSettings()
    }

    suspend fun updateAccountSettings(
        payload: AccountSettingsUpdate,
    ): Result<AccountSettings> = safeApiCall {
        api.updateAccountSettings(payload)
    }

    suspend fun getLoginEvents(): Result<List<LoginEvent>> = safeApiCall {
        api.getLoginEvents()
    }

    suspend fun getAccountUsage(): Result<AccountUsage> = safeApiCall {
        api.getAccountUsage()
    }

    suspend fun updateProfile(
        payload: ProfileUpdatePayload,
    ): Result<PublicUser> = safeApiCall {
        val response = api.updateProfile(payload)
        if (!payload.newPassword.isNullOrEmpty()) authRepository.forgetPassword(response.user.email)
        authRepository.applyAuthResponse(response)
    }

    suspend fun uploadAvatar(
        uri: Uri,
        onProgress: (uploadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): Result<PublicUser> = safeApiCall {
        val metadata = MediaUriResolver.readMetadata(contentResolver, uri, defaultPrefix = "avatar")
        if (metadata.sizeBytes == 0L) {
            throw ApiException(ParsedApiError(statusCode = 400, message = "头像文件为空"))
        }
        if (metadata.sizeBytes > MAX_AVATAR_BYTES) {
            throw ApiException(ParsedApiError(statusCode = 413, message = "头像不能超过 5 MB"))
        }
        val avatarPart = MediaUriResolver.buildMultipartPart(
            contentResolver = contentResolver,
            uri = uri,
            fieldName = "avatar",
            metadata = metadata,
            onProgress = onProgress,
        )
        val response = api.uploadAvatar(avatarPart)
        authRepository.applyAuthResponse(response)
    }

    suspend fun revokeOtherSessions(): Result<PublicUser> = safeApiCall {
        val response = api.revokeOtherSessions()
        authRepository.applyAuthResponse(response)
    }

    suspend fun getMfaStatus(): Result<MfaStatusResponse> = safeApiCall {
        api.getMfaStatus()
    }

    suspend fun setupMfa(): Result<MfaSetupResponse> = safeApiCall {
        api.setupMfa()
    }

    suspend fun enableMfa(code: String): Result<PublicUser> = safeApiCall {
        val response = api.enableMfa(TotpConfirmPayload(code = code.trim()))
        authRepository.applyAuthResponse(response)
    }

    suspend fun disableMfa(
        password: String,
        code: String,
    ): Result<PublicUser> = safeApiCall {
        val response = api.disableMfa(
            TotpDisablePayload(password = password, code = code.trim()),
        )
        authRepository.applyAuthResponse(response)
    }

    companion object {
        private const val MAX_AVATAR_BYTES = 5L * 1024L * 1024L
    }
}
