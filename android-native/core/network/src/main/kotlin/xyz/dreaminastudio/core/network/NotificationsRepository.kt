package xyz.dreaminastudio.core.network

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import xyz.dreaminastudio.core.model.NotificationRecord
import xyz.dreaminastudio.core.model.ReadAllNotificationsResponse
import xyz.dreaminastudio.core.model.SiteBannerRecord

class NotificationsRepository(
    private val api: DreaminaApi,
    private val streamClient: NotificationStreamClient,
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val stateMutex = Mutex()
    private val seenIds = mutableSetOf<String>()

    private val _notifications = MutableStateFlow<List<NotificationRecord>>(emptyList())
    val notifications: StateFlow<List<NotificationRecord>> = _notifications.asStateFlow()

    private val _unreadCount = MutableStateFlow(0)
    val unreadCount: StateFlow<Int> = _unreadCount.asStateFlow()

    private val _activeBanner = MutableStateFlow<SiteBannerRecord?>(null)
    val activeBanner: StateFlow<SiteBannerRecord?> = _activeBanner.asStateFlow()

    private val _incomingNotifications = MutableSharedFlow<NotificationRecord>(
        replay = 0,
        extraBufferCapacity = 32,
    )
    val incomingNotifications: SharedFlow<NotificationRecord> = _incomingNotifications.asSharedFlow()

    private var activeUserId: String? = null
    private var sessionJob: Job? = null

    fun start(userId: String) {
        if (userId.isBlank()) return
        if (activeUserId == userId && sessionJob?.isActive == true) {
            return
        }
        stop()
        activeUserId = userId

        sessionJob = scope.launch {
            val initialResult = refresh()
            var baselineEstablished = initialResult.isSuccess
            val initialCursor = _notifications.value.maxOfOrNull { it.createdAt } ?: 0.0

            streamClient.events(initialAfter = initialCursor).collect { event ->
                when (event) {
                    is NotificationStreamEvent.NewNotification -> {
                        val record = event.notification
                        val isNew = mergeIncomingNotification(record)
                        if (baselineEstablished && isNew && record.readAt == null) {
                            _incomingNotifications.tryEmit(record)
                        }
                    }
                    is NotificationStreamEvent.BannerChanged -> {
                        refreshBanner()
                        if (!baselineEstablished) {
                            baselineEstablished = refreshNotifications().isSuccess
                        }
                    }
                }
            }
        }
    }

    fun stop() {
        sessionJob?.cancel()
        sessionJob = null
        activeUserId = null
        seenIds.clear()
        _notifications.value = emptyList()
        _unreadCount.value = 0
        _activeBanner.value = null
    }

    suspend fun refresh(): Result<List<NotificationRecord>> = coroutineScope {
        val bannerDeferred = async { refreshBanner() }
        val notificationsResult = refreshNotifications()
        bannerDeferred.await()
        notificationsResult
    }

    suspend fun markRead(notificationId: String): Result<NotificationRecord> = safeApiCall {
        val updated = api.markNotificationRead(notificationId)
        stateMutex.withLock {
            seenIds.add(updated.id)
            val list = _notifications.value.map {
                if (it.id == updated.id) updated else it
            }
            applyNotificationsLocked(list)
        }
        updated
    }

    suspend fun markAllRead(): Result<ReadAllNotificationsResponse> = safeApiCall {
        val result = api.markAllNotificationsRead()
        val nowSeconds = System.currentTimeMillis() / 1000.0
        stateMutex.withLock {
            val list = _notifications.value.map { item ->
                if (item.readAt == null) item.copy(readAt = nowSeconds) else item
            }
            applyNotificationsLocked(list)
        }
        result
    }

    suspend fun dismissBanner(notificationId: String): Result<Unit> = safeApiCall {
        val response = api.dismissSiteBanner(notificationId)
        response.toUnitResult().getOrThrow()
        if (_activeBanner.value?.id == notificationId) {
            _activeBanner.value = null
        }
    }

    private suspend fun refreshNotifications(): Result<List<NotificationRecord>> = safeApiCall {
        val remote = api.getNotifications(unreadOnly = false, limit = DEFAULT_LIMIT)
        stateMutex.withLock {
            remote.forEach { seenIds.add(it.id) }
            applyNotificationsLocked(remote)
        }
        remote
    }

    private suspend fun refreshBanner(): Result<SiteBannerRecord?> = safeApiCall {
        val banner = parseBanner(api.getSiteBanner())
        _activeBanner.value = banner
        banner
    }

    private suspend fun mergeIncomingNotification(record: NotificationRecord): Boolean {
        if (record.id.isBlank()) return false
        return stateMutex.withLock {
            val isNew = seenIds.add(record.id)
            val current = _notifications.value
            val updated = if (current.any { it.id == record.id }) {
                current.map { if (it.id == record.id) record else it }
            } else {
                listOf(record) + current
            }
            applyNotificationsLocked(updated)
            isNew
        }
    }

    private fun applyNotificationsLocked(list: List<NotificationRecord>) {
        val sorted = list.sortedByDescending { it.createdAt }
        _notifications.value = sorted
        _unreadCount.value = sorted.count { it.readAt == null }
    }

    private fun parseBanner(element: JsonElement): SiteBannerRecord? {
        if (element is JsonNull) return null
        return DreaminaJson.instance.decodeFromJsonElement(SiteBannerRecord.serializer(), element)
    }

    companion object {
        const val DEFAULT_LIMIT = 50
    }
}
