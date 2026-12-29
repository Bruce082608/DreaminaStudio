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
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import xyz.dreaminastudio.core.model.NotificationRecord
import xyz.dreaminastudio.core.model.ReadAllNotificationsResponse
import xyz.dreaminastudio.core.model.SiteBannerRecord

class NotificationsRepository(
    private val api: DreaminaApi,
    private val streamClient: NotificationStreamClient,
    private val onAccountChanged: suspend (String, NotificationStreamEvent.AccountChanged) -> Unit = { _, _ -> },
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val state = AccountState()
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

        val owner = state.Session()
        sessionJob = scope.launch {
            val initialResult = refresh(owner)
            var baselineEstablished = initialResult.isSuccess
            val initialCursor = _notifications.value.maxOfOrNull { it.createdAt } ?: 0.0

            streamClient.events(initialAfter = initialCursor).collect { event ->
                when (event) {
                    is NotificationStreamEvent.AccountChanged -> onAccountChanged(userId, event)
                    is NotificationStreamEvent.NewNotification -> {
                        val record = event.notification
                        if (record.recipientUserId.isNotBlank() && record.recipientUserId != userId) return@collect
                        owner.ifCurrent {
                            val isNew = mergeIncomingNotification(record)
                            if (baselineEstablished && isNew && record.readAt == null) {
                                _incomingNotifications.tryEmit(record)
                            }
                        }
                    }
                    is NotificationStreamEvent.BannerChanged -> {
                        refreshBanner(owner)
                        if (!baselineEstablished) {
                            baselineEstablished = refreshNotifications(owner).isSuccess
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
        state.reset {
            seenIds.clear()
            _notifications.value = emptyList()
            _unreadCount.value = 0
            _activeBanner.value = null
        }
    }

    suspend fun refresh(): Result<List<NotificationRecord>> = refresh(state.Session())

    private suspend fun refresh(owner: AccountState.Session): Result<List<NotificationRecord>> = coroutineScope {
        val bannerDeferred = async { refreshBanner(owner) }
        val notificationsResult = refreshNotifications(owner)
        bannerDeferred.await()
        notificationsResult
    }

    suspend fun markRead(notificationId: String): Result<NotificationRecord> = state.call {
        val updated = api.markNotificationRead(notificationId)
        publish {
            seenIds.add(updated.id)
            val list = _notifications.value.map {
                if (it.id == updated.id) updated else it
            }
            applyNotificationsLocked(list)
        }
        updated
    }

    suspend fun markAllRead(): Result<ReadAllNotificationsResponse> = state.call {
        val result = api.markAllNotificationsRead()
        val nowSeconds = System.currentTimeMillis() / 1000.0
        publish {
            val list = _notifications.value.map { item ->
                if (item.readAt == null) item.copy(readAt = nowSeconds) else item
            }
            applyNotificationsLocked(list)
        }
        result
    }

    suspend fun dismissBanner(notificationId: String): Result<Unit> = state.call {
        val response = api.dismissSiteBanner(notificationId)
        response.toUnitResult().getOrThrow()
        publish {
            if (_activeBanner.value?.id == notificationId) _activeBanner.value = null
        }
    }

    private suspend fun refreshNotifications(owner: AccountState.Session): Result<List<NotificationRecord>> = owner.call {
        val remote = api.getNotifications(unreadOnly = false, limit = DEFAULT_LIMIT)
        publish {
            remote.forEach { seenIds.add(it.id) }
            applyNotificationsLocked(remote)
        }
        remote
    }

    private suspend fun refreshBanner(owner: AccountState.Session): Result<SiteBannerRecord?> = owner.call {
        val banner = parseBanner(api.getSiteBanner())
        publish { _activeBanner.value = banner }
        banner
    }

    private fun mergeIncomingNotification(record: NotificationRecord): Boolean {
        if (record.id.isBlank()) return false
        val isNew = seenIds.add(record.id)
        val current = _notifications.value
        val updated = if (current.any { it.id == record.id }) {
            current.map { if (it.id == record.id) record else it }
        } else {
            listOf(record) + current
        }
        applyNotificationsLocked(updated)
        return isNew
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
