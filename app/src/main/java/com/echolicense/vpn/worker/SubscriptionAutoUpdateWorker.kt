package com.echolicense.vpn.worker

import android.content.Context
import androidx.work.*
import com.echolicense.vpn.core.VpnStateManager
import com.echolicense.vpn.data.ConnectionState
import com.echolicense.vpn.data.SubscriptionCacheStore
import com.echolicense.vpn.data.SubscriptionRepository
import java.util.concurrent.TimeUnit

class SubscriptionAutoUpdateWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    companion object {
        private const val WORK_NAME = "echolicense_sub_auto_update_12h"
        const val KEY_LAST_SUB_UPDATED_AT = "last_sub_updated_at"

        fun schedule(context: Context, replace: Boolean = false) {
            val request = PeriodicWorkRequestBuilder<SubscriptionAutoUpdateWorker>(12, TimeUnit.HOURS)
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .build()

            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                if (replace) ExistingPeriodicWorkPolicy.UPDATE else ExistingPeriodicWorkPolicy.KEEP,
                request
            )
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
        }
    }

    override suspend fun doWork(): Result {
        val prefs = applicationContext.getSharedPreferences(TrafficAlertWorker.PREFS_NAME, Context.MODE_PRIVATE)
        val subUrl = prefs.getString(TrafficAlertWorker.KEY_SUB_URL, null)
        if (subUrl.isNullOrBlank()) return Result.success()

        return try {
            val repo = SubscriptionRepository()
            val (subInfo, servers) = repo.fetchSubscription(subUrl, applicationContext)
            val sorted = repo.pingAllServers(servers, applicationContext)
            val now = System.currentTimeMillis()
            prefs.edit().putLong(KEY_LAST_SUB_UPDATED_AT, now).apply()

            var savedChoice = VpnStateManager.state.value.activeServer
            VpnStateManager.update { state ->
                val matchedActive = SubscriptionCacheStore.resolveActiveServer(
                    applicationContext,
                    sorted,
                    state.activeServer,
                    state.aiProOnly,
                    state.gamingOnly
                )
                savedChoice = matchedActive
                state.copy(
                    subscriptionInfo = subInfo,
                    servers = sorted,
                    activeServer = matchedActive,
                    lastSubUpdatedAt = now
                )
            }
            val effectiveSubId = VpnStateManager.state.value.activeSubscriptionId
                ?: prefs.getString("active_subscription_id", null)
                ?: prefs.getString("cached_servers_v2_sub_id", null)
            if (sorted.isNotEmpty()) {
                SubscriptionCacheStore.saveServers(applicationContext, effectiveSubId, sorted)
            }
            SubscriptionCacheStore.saveSubInfo(applicationContext, subInfo)
            SubscriptionCacheStore.saveSelectedServer(applicationContext, savedChoice)

            TrafficAlertWorker.evaluateAndNotify(applicationContext, subInfo)
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }
}
