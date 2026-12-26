package xyz.dreaminastudio.core.network

import kotlinx.serialization.json.JsonElement
import okhttp3.MultipartBody
import okhttp3.RequestBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Multipart
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Part
import retrofit2.http.Path
import retrofit2.http.Query
import xyz.dreaminastudio.core.model.AccountSettings
import xyz.dreaminastudio.core.model.AccountSettingsUpdate
import xyz.dreaminastudio.core.model.AccountUsage
import xyz.dreaminastudio.core.model.ActionApprovalPayload
import xyz.dreaminastudio.core.model.AgentCreatePayload
import xyz.dreaminastudio.core.model.AgentRun
import xyz.dreaminastudio.core.model.AgentRunAutoRetryUpdate
import xyz.dreaminastudio.core.model.AgentUploadResponse
import xyz.dreaminastudio.core.model.AndroidReleaseCheckResponse
import xyz.dreaminastudio.core.model.AuthPayload
import xyz.dreaminastudio.core.model.AuthResponse
import xyz.dreaminastudio.core.model.AutopilotUpdatePayload
import xyz.dreaminastudio.core.model.BillingOverview
import xyz.dreaminastudio.core.model.ConversationUpdatePayload
import xyz.dreaminastudio.core.model.CreationContract
import xyz.dreaminastudio.core.model.DeleteFolderResponse
import xyz.dreaminastudio.core.model.DeleteHistoryRunsResponse
import xyz.dreaminastudio.core.model.DirectorConversationActivity
import xyz.dreaminastudio.core.model.DirectorConversationDetail
import xyz.dreaminastudio.core.model.DirectorConversationSummary
import xyz.dreaminastudio.core.model.DirectorConversationUpdateResponse
import xyz.dreaminastudio.core.model.DirectorDeleteResponse
import xyz.dreaminastudio.core.model.DirectorModelAvailability
import xyz.dreaminastudio.core.model.DirectorStopRetriesResponse
import xyz.dreaminastudio.core.model.EmailVerificationRequest
import xyz.dreaminastudio.core.model.PasswordResetPayload
import xyz.dreaminastudio.core.model.EmailVerificationResponse
import xyz.dreaminastudio.core.model.FirstTrialCheckout
import xyz.dreaminastudio.core.model.FollowUpCreatePayload
import xyz.dreaminastudio.core.model.FollowUpQuoteResponse
import xyz.dreaminastudio.core.model.GenerationPricingResponse
import xyz.dreaminastudio.core.model.HealthStatus
import xyz.dreaminastudio.core.model.HistoryDeletePayload
import xyz.dreaminastudio.core.model.HistoryFolderCreatePayload
import xyz.dreaminastudio.core.model.HistoryGroupDetailResponse
import xyz.dreaminastudio.core.model.HistoryGroupRenamePayload
import xyz.dreaminastudio.core.model.HistoryMovePayload
import xyz.dreaminastudio.core.model.HistoryPageResponse
import xyz.dreaminastudio.core.model.InspirationAnalysisInput
import xyz.dreaminastudio.core.model.InspirationCandidate
import xyz.dreaminastudio.core.model.InspirationConfig
import xyz.dreaminastudio.core.model.InspirationReportRecord
import xyz.dreaminastudio.core.model.LibraryAsset
import xyz.dreaminastudio.core.model.LibraryAssetOrderPayload
import xyz.dreaminastudio.core.model.LibraryAssetRenamePayload
import xyz.dreaminastudio.core.model.LoginEvent
import xyz.dreaminastudio.core.model.MfaSetupResponse
import xyz.dreaminastudio.core.model.MfaStatusResponse
import xyz.dreaminastudio.core.model.ModelAvailabilityResponse
import xyz.dreaminastudio.core.model.MoveRunsResponse
import xyz.dreaminastudio.core.model.NotificationRecord
import xyz.dreaminastudio.core.model.OutputFolder
import xyz.dreaminastudio.core.model.OutputFoldersResponse
import xyz.dreaminastudio.core.model.ProfileUpdatePayload
import xyz.dreaminastudio.core.model.PublicUser
import xyz.dreaminastudio.core.model.ReadAllNotificationsResponse
import xyz.dreaminastudio.core.model.RechargeCodeInput
import xyz.dreaminastudio.core.model.RechargeCodeResult
import xyz.dreaminastudio.core.model.RechargePackage
import xyz.dreaminastudio.core.model.RegisterPayload
import xyz.dreaminastudio.core.model.RenameGroupResponse
import xyz.dreaminastudio.core.model.ShotEditPayload
import xyz.dreaminastudio.core.model.StudioActionView
import xyz.dreaminastudio.core.model.TakeGeneratePayload
import xyz.dreaminastudio.core.model.TakeQuoteResponse
import xyz.dreaminastudio.core.model.TakeSelectPayload
import xyz.dreaminastudio.core.model.TotpConfirmPayload
import xyz.dreaminastudio.core.model.TotpDisablePayload
import xyz.dreaminastudio.core.model.UploadPolicyResponse

interface DreaminaApi {

    @GET("health")
    suspend fun health(): HealthStatus

    @GET("creation-contract")
    suspend fun getCreationContract(): CreationContract

    @GET("models/availability")
    suspend fun getModelAvailability(): ModelAvailabilityResponse

    @GET("pricing")
    suspend fun getPricing(): GenerationPricingResponse

    @POST("auth/login")
    suspend fun login(@Body payload: AuthPayload): AuthResponse

    @POST("auth/register/code")
    suspend fun requestRegistrationCode(
        @Body payload: EmailVerificationRequest,
    ): EmailVerificationResponse

    @POST("auth/password-reset/code")
    suspend fun requestPasswordResetCode(@Body payload: EmailVerificationRequest): EmailVerificationResponse

    @POST("auth/password-reset")
    suspend fun resetPassword(@Body payload: PasswordResetPayload): Response<Unit>

    @POST("auth/register")
    suspend fun register(@Body payload: RegisterPayload): AuthResponse

    @GET("auth/me")
    suspend fun getMe(): PublicUser

    @POST("auth/refresh")
    suspend fun refreshToken(): AuthResponse

    @GET("app/android/latest")
    suspend fun checkAndroidUpdate(
        @Query("currentVersionCode") currentVersionCode: Int? = null,
        @Query("currentWebVersion") currentWebVersion: Int = 0,
    ): AndroidReleaseCheckResponse

    // ---------- Agent Uploads ----------

    @GET("agent/upload-policy")
    suspend fun getUploadPolicy(): UploadPolicyResponse

    @Multipart
    @POST("agent/uploads")
    suspend fun uploadReference(
        @Part image: MultipartBody.Part,
        @Header("Idempotency-Key") idempotencyKey: String? = null,
    ): AgentUploadResponse

    // ---------- Agent Runs ----------

    @POST("agent/runs")
    suspend fun createAgentRun(
        @Body payload: AgentCreatePayload,
        @Header("Idempotency-Key") idempotencyKey: String? = null,
    ): AgentRun

    @GET("agent/runs")
    suspend fun getAgentRuns(
        @Query("limit") limit: Int = 50,
        @Query("active") active: Boolean = false,
    ): List<AgentRun>

    @GET("agent/runs/{runId}")
    suspend fun getAgentRun(
        @Path("runId") runId: String,
        @Query("follow_retry") followRetry: Boolean = false,
    ): AgentRun

    @POST("agent/runs/{runId}/cancel")
    suspend fun cancelAgentRun(
        @Path("runId") runId: String,
    ): AgentRun

    @DELETE("agent/runs/{runId}")
    suspend fun deleteAgentRun(
        @Path("runId") runId: String,
    ): Response<Unit>

    @PATCH("agent/runs/{runId}/auto-retry")
    suspend fun setAgentRunAutoRetry(
        @Path("runId") runId: String,
        @Body payload: AgentRunAutoRetryUpdate,
    ): AgentRun

    // ---------- Follow-ups ----------

    @GET("agent/runs/{runId}/follow-ups/quote")
    suspend fun quoteFollowUp(
        @Path("runId") runId: String,
        @Query("kind") kind: String,
        @Query("resolution") resolution: String = "",
        @Query("mode") mode: String = "",
    ): FollowUpQuoteResponse

    @POST("agent/runs/{runId}/follow-ups")
    suspend fun createFollowUp(
        @Path("runId") runId: String,
        @Body payload: FollowUpCreatePayload,
        @Header("Idempotency-Key") idempotencyKey: String? = null,
    ): AgentRun

    // ---------- History & Folders ----------

    @GET("agent/history")
    suspend fun getHistory(
        @Query("limit") limit: Int = 12,
        @Query("cursor") cursor: String? = null,
        @Query("category") category: String = "all",
        @Query("q") q: String = "",
    ): HistoryPageResponse

    @GET("agent/history/group")
    suspend fun getHistoryGroup(
        @Query("key") key: String,
        @Query("limit") limit: Int = 48,
        @Query("offset") offset: Int = 0,
    ): HistoryGroupDetailResponse

    @PATCH("agent/history/group")
    suspend fun renameHistoryGroup(
        @Body payload: HistoryGroupRenamePayload,
    ): RenameGroupResponse

    @POST("agent/history/move")
    suspend fun moveHistoryRuns(
        @Body payload: HistoryMovePayload,
    ): MoveRunsResponse

    @POST("agent/history/delete")
    suspend fun deleteHistoryRuns(
        @Body payload: HistoryDeletePayload,
    ): DeleteHistoryRunsResponse

    @GET("agent/folders")
    suspend fun getOutputFolders(): OutputFoldersResponse

    @POST("agent/folders")
    suspend fun createOutputFolder(
        @Body payload: HistoryFolderCreatePayload,
    ): OutputFolder

    @DELETE("agent/folders")
    suspend fun deleteOutputFolder(
        @Query("key") key: String,
    ): DeleteFolderResponse

    // ---------- Studio Agent (AI Director) ----------

    @GET("studio-agent/models")
    suspend fun getDirectorModels(): DirectorModelAvailability

    @GET("studio-agent/conversations")
    suspend fun getDirectorConversations(): List<DirectorConversationSummary>

    @PATCH("studio-agent/conversations/{conversationId}")
    suspend fun updateDirectorConversation(
        @Path("conversationId") conversationId: String,
        @Body payload: ConversationUpdatePayload,
    ): DirectorConversationUpdateResponse

    @GET("studio-agent/conversations/{conversationId}")
    suspend fun getDirectorConversation(
        @Path("conversationId") conversationId: String,
        @Query("limit") limit: Int? = null,
        @Query("before") before: Int? = null,
        @Query("version") version: Double? = null,
    ): DirectorConversationDetail

    @GET("studio-agent/conversations/{conversationId}/activity")
    suspend fun getDirectorConversationActivity(
        @Path("conversationId") conversationId: String,
    ): DirectorConversationActivity

    @POST("studio-agent/conversations/{conversationId}/stop-retries")
    suspend fun stopDirectorConversationRetries(
        @Path("conversationId") conversationId: String,
    ): DirectorStopRetriesResponse

    @DELETE("studio-agent/conversations/{conversationId}")
    suspend fun deleteDirectorConversation(
        @Path("conversationId") conversationId: String,
    ): DirectorDeleteResponse

    @GET("studio-agent/actions/{actionId}")
    suspend fun getDirectorAction(
        @Path("actionId") actionId: String,
    ): StudioActionView

    @POST("studio-agent/actions/{actionId}/approve")
    suspend fun approveDirectorAction(
        @Path("actionId") actionId: String,
        @Body payload: ActionApprovalPayload = ActionApprovalPayload(),
    ): StudioActionView

    @POST("studio-agent/actions/{actionId}/shots/{index}/edit")
    suspend fun editDirectorShot(
        @Path("actionId") actionId: String,
        @Path("index") index: Int,
        @Body payload: ShotEditPayload,
    ): StudioActionView

    @GET("studio-agent/actions/{actionId}/shots/{index}/takes/quote")
    suspend fun quoteDirectorTake(
        @Path("actionId") actionId: String,
        @Path("index") index: Int,
        @Query("kind") kind: String,
    ): TakeQuoteResponse

    @POST("studio-agent/actions/{actionId}/shots/{index}/takes")
    suspend fun generateDirectorTake(
        @Path("actionId") actionId: String,
        @Path("index") index: Int,
        @Body payload: TakeGeneratePayload,
    ): StudioActionView

    @POST("studio-agent/actions/{actionId}/shots/{index}/takes/select")
    suspend fun selectDirectorTake(
        @Path("actionId") actionId: String,
        @Path("index") index: Int,
        @Body payload: TakeSelectPayload,
    ): StudioActionView

    @POST("studio-agent/actions/{actionId}/autopilot")
    suspend fun updateDirectorAutopilot(
        @Path("actionId") actionId: String,
        @Body payload: AutopilotUpdatePayload,
    ): StudioActionView

    @POST("studio-agent/actions/{actionId}/dismiss")
    suspend fun dismissDirectorAction(
        @Path("actionId") actionId: String,
    ): StudioActionView

    // ---------- Asset Library ----------

    @GET("agent/assets")
    suspend fun getLibraryAssets(): List<LibraryAsset>

    @Multipart
    @POST("agent/assets")
    suspend fun uploadLibraryAsset(
        @Part image: MultipartBody.Part,
        @Part("category") category: RequestBody? = null,
        @Header("Idempotency-Key") idempotencyKey: String? = null,
    ): LibraryAsset

    @PUT("agent/assets/order")
    suspend fun reorderLibraryAssets(
        @Body payload: LibraryAssetOrderPayload,
    ): List<LibraryAsset>

    @PATCH("agent/assets/{assetId}")
    suspend fun updateLibraryAsset(
        @Path("assetId") assetId: String,
        @Body payload: LibraryAssetRenamePayload,
    ): LibraryAsset

    @DELETE("agent/assets/{assetId}")
    suspend fun deleteLibraryAsset(
        @Path("assetId") assetId: String,
    ): Response<Unit>

    // ---------- Studio Inspiration ----------

    @GET("inspiration/config")
    suspend fun getInspirationConfig(): InspirationConfig

    @GET("inspiration/search")
    suspend fun searchInspiration(
        @Query("q") q: String = "新角色",
    ): List<InspirationCandidate>

    @POST("inspiration/reports")
    suspend fun createInspirationReport(
        @Body payload: InspirationAnalysisInput,
    ): InspirationReportRecord

    @GET("inspiration/reports")
    suspend fun listInspirationReports(): List<InspirationReportRecord>

    @GET("inspiration/reports/{identifier}")
    suspend fun getInspirationReport(
        @Path("identifier") identifier: String,
    ): InspirationReportRecord

    // ---------- Billing ----------

    @GET("billing/me")
    suspend fun getBillingOverview(): BillingOverview

    @GET("billing/packages")
    suspend fun getPublicPackages(): List<RechargePackage>

    @POST("billing/redeem")
    suspend fun redeemRechargeCode(
        @Body payload: RechargeCodeInput,
    ): RechargeCodeResult

    @POST("billing/first-trial/checkout")
    suspend fun checkoutFirstTrial(): FirstTrialCheckout

    // ---------- Notifications & Banner ----------

    @GET("notifications")
    suspend fun getNotifications(
        @Query("unread_only") unreadOnly: Boolean = false,
        @Query("limit") limit: Int = 50,
    ): List<NotificationRecord>

    @POST("notifications/read-all")
    suspend fun markAllNotificationsRead(): ReadAllNotificationsResponse

    @POST("notifications/{notificationId}/read")
    suspend fun markNotificationRead(
        @Path("notificationId") notificationId: String,
    ): NotificationRecord

    @GET("notifications/banner")
    suspend fun getSiteBanner(): JsonElement

    @POST("notifications/banner/{notificationId}/dismiss")
    suspend fun dismissSiteBanner(
        @Path("notificationId") notificationId: String,
    ): Response<Unit>

    // ---------- Profile & Security ----------

    @GET("auth/me/settings")
    suspend fun getAccountSettings(): AccountSettings

    @PATCH("auth/me/settings")
    suspend fun updateAccountSettings(
        @Body payload: AccountSettingsUpdate,
    ): AccountSettings

    @GET("auth/me/logins")
    suspend fun getLoginEvents(): List<LoginEvent>

    @GET("auth/me/usage")
    suspend fun getAccountUsage(): AccountUsage

    @PATCH("auth/me")
    suspend fun updateProfile(
        @Body payload: ProfileUpdatePayload,
    ): AuthResponse

    @Multipart
    @POST("auth/me/avatar")
    suspend fun uploadAvatar(
        @Part avatar: MultipartBody.Part,
    ): AuthResponse

    @POST("auth/revoke-sessions")
    suspend fun revokeOtherSessions(): AuthResponse

    @GET("auth/me/mfa")
    suspend fun getMfaStatus(): MfaStatusResponse

    @POST("auth/me/mfa/setup")
    suspend fun setupMfa(): MfaSetupResponse

    @POST("auth/me/mfa/enable")
    suspend fun enableMfa(
        @Body payload: TotpConfirmPayload,
    ): AuthResponse

    @POST("auth/me/mfa/disable")
    suspend fun disableMfa(
        @Body payload: TotpDisablePayload,
    ): AuthResponse
}
