package com.echolicense.vpn

import com.echolicense.vpn.data.SubscriptionCacheStore

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.echolicense.vpn.core.EcholicenseVpnService
import com.echolicense.vpn.core.VpnStateManager
import com.echolicense.vpn.data.*
import com.echolicense.vpn.ui.MainScreen
import com.echolicense.vpn.worker.AnnouncementWorker
import com.echolicense.vpn.worker.SubscriptionAutoUpdateWorker
import com.echolicense.vpn.worker.TrafficAlertWorker
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.launch
import kotlinx.coroutines.isActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.Job
import kotlinx.coroutines.Dispatchers
import com.echolicense.vpn.core.LivePingMonitor
import java.io.File
import com.echolicense.vpn.core.AppUpdater
import com.echolicense.vpn.core.UpdateCheckWorker
import com.echolicense.vpn.core.AppUpdateNotifier
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

class MainActivity : ComponentActivity() {

    companion object {
        private const val KEY_MTU = "custom_mtu"
        private const val KEY_AUTO_MTU = "auto_mtu"
        private const val KEY_MANUAL_DNS = "manual_dns"
        private const val KEY_LANG = "app_lang"
        private const val KEY_ADBLOCK = "adblock_enabled"
        private const val KEY_LAN_MIRROR = "lan_mirror_bypass"
        private const val KEY_GPS_OVERRIDE = "ai_pro_gps_override"
        private const val KEY_SMART_FAILOVER = "smart_failover"
        private const val KEY_SMART_AI_ROUTING = "smart_ai_routing"
        private const val KEY_APP_SPLIT_MODE = "app_split_mode"
        private const val KEY_CUSTOM_SPLIT_APPS = "custom_split_apps"
        private const val KEY_SUBS_JSON = "saved_subscriptions_json"
        private const val KEY_ACTIVE_SUB_ID = "active_subscription_id"
        private const val KEY_MUX_ENABLED = "mux_enabled"
        private const val KEY_MUX_CONC = "mux_concurrency"
        private const val KEY_MUX_XUDP = "mux_xudp"
        private const val KEY_MUX_UDP443 = "mux_udp443"
    }

    private val repo = SubscriptionRepository()
    private var cachedUpdateApk: File? = null
    private var updateJob: Job? = null
    private var idlePingJob: Job? = null
    private val prefs by lazy { getSharedPreferences(TrafficAlertWorker.PREFS_NAME, Context.MODE_PRIVATE) }

    private val vpnPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == RESULT_OK) {
            dispatchVpnAction(EcholicenseVpnService.ACTION_CONNECT)
        }
    }

    private val notifPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { }

    private val qrScannerLauncher = registerForActivityResult(ScanContract()) { result ->
        val scanned = result.contents?.trim()
        if (!scanned.isNullOrBlank()) {
            val count = VpnStateManager.state.value.subscriptions.size + 1
            handleAddSubscription("QR Sub #$count", scanned)
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.getBooleanExtra(AppUpdateNotifier.EXTRA_OPEN_UPDATE, false)) {
            intent.removeExtra(AppUpdateNotifier.EXTRA_OPEN_UPDATE)
            VpnStateManager.update { it.copy(openUpdateDialogRequest = true) }
        }
        handleDeepLinkIntent(intent)
    }

    override fun onStart() {
        super.onStart()
        idlePingJob?.cancel()
        idlePingJob = lifecycleScope.launch(Dispatchers.IO) {
            while (isActive) {
                if (VpnStateManager.state.value.connectionState != ConnectionState.CONNECTED) {
                    val dMs = LivePingMonitor.probeDirect1111()
                    VpnStateManager.update { st ->
                        if (st.connectionState == ConnectionState.CONNECTED) st
                        else {
                            val nextHist = if (dMs > 0) (st.directPingHistory + dMs).takeLast(16) else st.directPingHistory
                            st.copy(
                                directPingMs = dMs,
                                directJitterMs = LivePingMonitor.computeJitter(nextHist),
                                directPingHistory = nextHist,
                                directAttempts = (st.directAttempts + (dMs > 0)).takeLast(10),
                                vpnPingMs = -1,
                                vpnJitterMs = -1,
                                vpnPingHistory = emptyList(),
                                vpnAttempts = emptyList()
                            )
                        }
                    }
                }
                delay(2500)
            }
        }
    }

    override fun onStop() {
        idlePingJob?.cancel()
        idlePingJob = null
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        val savedLang = if (prefs.getString(KEY_LANG, "en") == "fa") AppLanguage.FA else AppLanguage.EN
        val savedAdBlock = prefs.getBoolean(KEY_ADBLOCK, true)
        val savedLanMirror = prefs.getBoolean(KEY_LAN_MIRROR, true)
        val savedGpsOverride = prefs.getBoolean(KEY_GPS_OVERRIDE, true)
        val savedSmartFailover = prefs.getBoolean(KEY_SMART_FAILOVER, true)
        val savedSmartAiRouting = prefs.getBoolean(KEY_SMART_AI_ROUTING, false)
        val savedAppSplitMode = prefs.getString(KEY_APP_SPLIT_MODE, "bypass") ?: "bypass"
        val savedCustomSplitApps = prefs.getStringSet(KEY_CUSTOM_SPLIT_APPS, emptySet())?.toSet() ?: emptySet()
        val savedMtu = prefs.getInt(KEY_MTU, 1360).coerceIn(1200, 1500)
        val savedAutoMtu = prefs.getBoolean(KEY_AUTO_MTU, true)
        val savedManualDns = prefs.getString(KEY_MANUAL_DNS, "").orEmpty()
        val savedMux = MuxConfig(
            enabled = prefs.getBoolean(KEY_MUX_ENABLED, false),
            concurrency = prefs.getInt(KEY_MUX_CONC, 8),
            xudpConcurrency = prefs.getInt(KEY_MUX_XUDP, 16),
            xudpProxyUDP443 = prefs.getString(KEY_MUX_UDP443, "reject") ?: "reject"
        )

        var subs = loadSubscriptions()
        var activeSubId = prefs.getString(KEY_ACTIVE_SUB_ID, null)
        val legacySub = prefs.getString(TrafficAlertWorker.KEY_SUB_URL, "").orEmpty()
        if (subs.isEmpty() && legacySub.isNotBlank()) {
            val item = SubscriptionItem(UUID.randomUUID().toString(), "Main Plan", legacySub)
            subs = listOf(item)
            activeSubId = item.id
            saveSubscriptions(subs, activeSubId)
        }
        val activeSub = subs.firstOrNull { it.id == activeSubId } ?: subs.firstOrNull()
        val cachedServers = SubscriptionCacheStore.loadServers(this, activeSub?.id).ifEmpty { if (subs.size <= 1) SubscriptionCacheStore.loadServers(this, null) else emptyList() }
        val cachedSubInfo = SubscriptionCacheStore.loadSubInfo(this)

        VpnStateManager.update { st ->
            val effectiveServers = st.servers.ifEmpty { cachedServers }
            val effectiveActive = if (st.servers.isNotEmpty() && st.activeServer != null) {
                st.activeServer
            } else {
                SubscriptionCacheStore.resolveActiveServer(
                    this,
                    effectiveServers,
                    st.activeServer,
                    st.aiProOnly,
                    st.gamingOnly
                )
            }
            val effectiveInfo = if (st.subscriptionInfo.hasUserInfo) st.subscriptionInfo else (cachedSubInfo ?: st.subscriptionInfo)
            st.copy(
                language = savedLang,
                adBlockerEnabled = savedAdBlock,
                lanMirrorBypassEnabled = savedLanMirror,
                aiProGpsOverrideEnabled = savedGpsOverride,
                smartFailoverEnabled = savedSmartFailover,
                smartAiRoutingEnabled = savedSmartAiRouting,
                appSplitMode = savedAppSplitMode,
                customSplitPackages = savedCustomSplitApps,
                mtu = savedMtu,
                autoMtuEnabled = savedAutoMtu,
                manualDns = savedManualDns,
                muxConfig = savedMux,
                subscriptions = subs,
                activeSubscriptionId = activeSub?.id,
                currentSubUrl = activeSub?.url.orEmpty(),
                servers = effectiveServers,
                activeServer = effectiveActive,
                subscriptionInfo = effectiveInfo
            )
        }

        AnnouncementWorker.schedule(this)
        UpdateCheckWorker.schedule(this)
        lifecycleScope.launch { AnnouncementWorker.fetchAndProcess(this@MainActivity) }
        checkAppUpdate(silent = true)
        if (intent?.getBooleanExtra(AppUpdateNotifier.EXTRA_OPEN_UPDATE, false) == true) {
            intent.removeExtra(AppUpdateNotifier.EXTRA_OPEN_UPDATE)
            VpnStateManager.update { it.copy(openUpdateDialogRequest = true) }
        }
        handleDeepLinkIntent(intent)
        intent?.data = null

        if (activeSub != null) {
            if (activeSub.url.startsWith("http://", true) || activeSub.url.startsWith("https://", true)) {
                SubscriptionAutoUpdateWorker.schedule(this, replace = false)
                if (VpnStateManager.state.value.servers.isEmpty()) {
                    loadSubscriptionUrl(activeSub.url)
                }
            }
        }

        setContent {
            val uiState by VpnStateManager.state.collectAsStateWithLifecycle()
            val dir = if (uiState.language == AppLanguage.FA) LayoutDirection.Rtl else LayoutDirection.Ltr

            CompositionLocalProvider(LocalLayoutDirection provides dir) {
                MainScreen(
                    uiState = uiState,
                    onToggleLanguage = {
                        val next = if (uiState.language == AppLanguage.FA) AppLanguage.EN else AppLanguage.FA
                        prefs.edit().putString(KEY_LANG, next.code).apply()
                        VpnStateManager.update { it.copy(language = next) }
                    },
                    onScanQrClick = { launchQrScanner() },
                    onPowerClick = { handlePowerToggle() },
                    onAddSubscription = { name, input -> handleAddSubscription(name, input) },
                    onSwitchSubscription = { item -> handleSwitchSubscription(item) },
                    onDeleteSubscription = { item -> handleDeleteSubscription(item) },
                    onRefreshSubscription = {
                        val url = VpnStateManager.state.value.currentSubUrl
                        if (url.isNotBlank()) loadSubscriptionUrl(url)
                    },
                    onSelectServer = { srv ->
                        SubscriptionCacheStore.saveSelectedServer(this@MainActivity, srv)
                        val wasConnected = VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED
                        VpnStateManager.update { it.copy(activeServer = srv, vpnPingMs = -1, vpnJitterMs = -1, vpnPingHistory = emptyList(), vpnAttempts = emptyList()) }
                        if (wasConnected) dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                    },
                    onSmartPingClick = { runSmartPing() },
                    onToggleIranSplit = { enabled ->
                        VpnStateManager.update { it.copy(iranSplitEnabled = enabled) }
                    },
                    onToggleLanMirrorBypass = { enabled ->
                        prefs.edit().putBoolean(KEY_LAN_MIRROR, enabled).apply()
                        VpnStateManager.update { it.copy(lanMirrorBypassEnabled = enabled) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onToggleGpsOverride = { enabled ->
                        prefs.edit().putBoolean(KEY_GPS_OVERRIDE, enabled).apply()
                        VpnStateManager.update {
                            it.copy(
                                aiProGpsOverrideEnabled = enabled,
                                gpsOverrideNeedsSetup = if (!enabled) false else it.gpsOverrideNeedsSetup
                            )
                        }
                    },
                    onOpenDevOptions = { openMockLocationSettings() },
                    onToggleSmartFailover = { enabled ->
                        prefs.edit().putBoolean(KEY_SMART_FAILOVER, enabled).apply()
                        VpnStateManager.update { it.copy(smartFailoverEnabled = enabled) }
                    },
                    onToggleSmartAiRouting = { enabled ->
                        prefs.edit().putBoolean(KEY_SMART_AI_ROUTING, enabled).apply()
                        VpnStateManager.update { it.copy(smartAiRoutingEnabled = enabled) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onUpdateAppSplit = { mode, pkgs ->
                        prefs.edit().putString(KEY_APP_SPLIT_MODE, mode).putStringSet(KEY_CUSTOM_SPLIT_APPS, pkgs).apply()
                        VpnStateManager.update { it.copy(appSplitMode = mode, customSplitPackages = pkgs) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onCheckUpdate = { checkAppUpdate(silent = false) },
                    onDownloadInstallUpdate = { downloadAndInstallUpdate() },
                    onToggleAdBlocker = { enabled ->
                        prefs.edit().putBoolean(KEY_ADBLOCK, enabled).apply()
                        VpnStateManager.update { it.copy(adBlockerEnabled = enabled) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onToggleAiPro = { handleToggleAiPro() },
                    onToggleGaming = { handleToggleGaming() },
                    onToggleAutoMtu = { enabled ->
                        prefs.edit().putBoolean(KEY_AUTO_MTU, enabled).apply()
                        VpnStateManager.update { it.copy(autoMtuEnabled = enabled) }
                    },
                    onChangeMtu = { newMtu ->
                        val clamped = newMtu.coerceIn(1200, 1500)
                        prefs.edit().putInt(KEY_MTU, clamped).putBoolean(KEY_AUTO_MTU, false).apply()
                        VpnStateManager.update { it.copy(mtu = clamped, autoMtuEnabled = false) }
                    },
                    onApplyReconnect = {
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onSaveManualDns = { dns ->
                        prefs.edit().putString(KEY_MANUAL_DNS, dns).apply()
                        VpnStateManager.update { it.copy(manualDns = dns) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onUpdateMuxConfig = { mux ->
                        prefs.edit()
                            .putBoolean(KEY_MUX_ENABLED, mux.enabled)
                            .putInt(KEY_MUX_CONC, mux.concurrency)
                            .putInt(KEY_MUX_XUDP, mux.xudpConcurrency)
                            .putString(KEY_MUX_UDP443, mux.xudpProxyUDP443)
                            .apply()
                        VpnStateManager.update { it.copy(muxConfig = mux) }
                        if (VpnStateManager.state.value.connectionState == ConnectionState.CONNECTED) {
                            dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT)
                        }
                    },
                    onDismissAnnouncement = { id -> AnnouncementWorker.dismissBanner(this@MainActivity, id) },
                    onOpenUrl = { url -> openExternalUrl(url) },
                    onOpenBot = { openTelegramBot(VpnStateManager.state.value.botUsername) }
                )
            }
        }
    }

    private fun launchQrScanner() {
        val isEn = VpnStateManager.state.value.language == AppLanguage.EN
        val options = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt(if (isEn) "Scan subscription or config QR Code" else "کد QR اشتراک یا کانفیگ را اسکن کنید")
            setBeepEnabled(true)
            setBarcodeImageEnabled(false)
            setOrientationLocked(false)
        }
        qrScannerLauncher.launch(options)
    }

    private fun loadSubscriptions(): List<SubscriptionItem> {
        val raw = prefs.getString(KEY_SUBS_JSON, null) ?: return emptyList()
        return runCatching {
            val arr = JSONArray(raw)
            (0 until arr.length()).map { i ->
                val obj = arr.getJSONObject(i)
                SubscriptionItem(
                    id = obj.getString("id"),
                    name = obj.getString("name"),
                    url = obj.getString("url")
                )
            }
        }.getOrDefault(emptyList())
    }

    private fun saveSubscriptions(list: List<SubscriptionItem>, activeId: String?) {
        val arr = JSONArray()
        list.forEach {
            arr.put(JSONObject().put("id", it.id).put("name", it.name).put("url", it.url))
        }
        val activeUrl = list.firstOrNull { it.id == activeId }?.url.orEmpty()
        val editor = prefs.edit()
            .putString(KEY_SUBS_JSON, arr.toString())
            .putString(KEY_ACTIVE_SUB_ID, activeId)
        if (activeUrl.startsWith("http://", true) || activeUrl.startsWith("https://", true)) {
            editor.putString(TrafficAlertWorker.KEY_SUB_URL, activeUrl)
        }
        editor.commit()
    }

    private fun handleAddSubscription(name: String, input: String) {
        val cleanInput = input.trim()
        if (cleanInput.isBlank()) return
        val isEn = VpnStateManager.state.value.language == AppLanguage.EN
        if (cleanInput.startsWith("http://", true) || cleanInput.startsWith("https://", true)) {
            val currentList = VpnStateManager.state.value.subscriptions.toMutableList()
            val existing = currentList.firstOrNull { it.url.equals(cleanInput, ignoreCase = true) }
            val targetItem = if (existing != null) {
                existing
            } else {
                val label = name.trim().ifBlank { if (isEn) "Sub #${currentList.size + 1}" else "اشتراک #${currentList.size + 1}" }
                SubscriptionItem(UUID.randomUUID().toString(), label, cleanInput).also { currentList.add(it) }
            }
            saveSubscriptions(currentList, targetItem.id)
            VpnStateManager.update {
                it.copy(
                    subscriptions = currentList,
                    activeSubscriptionId = targetItem.id,
                    currentSubUrl = targetItem.url
                )
            }
            loadSubscriptionUrl(targetItem.url)
        } else {
            val parsed = repo.parseSingleInput(cleanInput)
            if (parsed.isEmpty()) {
                VpnStateManager.update {
                    it.copy(statusMessage = if (isEn) "Invalid QR / config" else "کانفیگ یا QR نامعتبر است")
                }
                return
            }
            val currentList = VpnStateManager.state.value.subscriptions.toMutableList()
            var activeId = VpnStateManager.state.value.activeSubscriptionId
            var currentUrl = VpnStateManager.state.value.currentSubUrl
            if (currentList.isEmpty() || activeId == null) {
                val manualItem = SubscriptionItem(
                    UUID.randomUUID().toString(),
                    name.trim().ifBlank { if (isEn) "Manual Configs" else "کانفیگ‌های دستی" },
                    "manual://local"
                )
                currentList.add(manualItem)
                activeId = manualItem.id
                currentUrl = manualItem.url
                saveSubscriptions(currentList, activeId)
            }
            val merged = VpnStateManager.state.value.servers + parsed
            val chosen = parsed.first()
            SubscriptionCacheStore.saveServers(this, activeId, merged)
            SubscriptionCacheStore.saveSelectedServer(this, chosen)
            VpnStateManager.update {
                it.copy(
                    subscriptions = currentList,
                    activeSubscriptionId = activeId,
                    currentSubUrl = currentUrl,
                    servers = merged,
                    activeServer = chosen,
                    statusMessage = if (isEn) "Config added & saved" else "کانفیگ اضافه و ذخیره شد"
                )
            }
        }
    }

    private fun handleSwitchSubscription(item: SubscriptionItem) {
        if (VpnStateManager.state.value.connectionState != ConnectionState.DISCONNECTED) {
            dispatchVpnAction(EcholicenseVpnService.ACTION_DISCONNECT)
        }
        saveSubscriptions(VpnStateManager.state.value.subscriptions, item.id)
        VpnStateManager.update { it.copy(activeSubscriptionId = item.id, currentSubUrl = item.url) }
        if (item.url.startsWith("http://", true) || item.url.startsWith("https://", true)) {
            loadSubscriptionUrl(item.url)
        }
    }

    private fun handleDeleteSubscription(item: SubscriptionItem) {
        val updated = VpnStateManager.state.value.subscriptions.filterNot { it.id == item.id }
        val wasActive = VpnStateManager.state.value.activeSubscriptionId == item.id
        val nextActive = if (wasActive) updated.firstOrNull() else {
            updated.firstOrNull { it.id == VpnStateManager.state.value.activeSubscriptionId }
        }
        saveSubscriptions(updated, nextActive?.id)

        if (wasActive && VpnStateManager.state.value.connectionState != ConnectionState.DISCONNECTED) {
            dispatchVpnAction(EcholicenseVpnService.ACTION_DISCONNECT)
        }

        if (nextActive == null) {
            TrafficAlertWorker.cancel(this)
            SubscriptionAutoUpdateWorker.cancel(this)
            SubscriptionCacheStore.clearAll(this)
            VpnStateManager.update {
                it.copy(
                    subscriptions = updated,
                    activeSubscriptionId = null,
                    currentSubUrl = "",
                    subscriptionInfo = SubscriptionInfo(),
                    servers = emptyList(),
                    activeServer = null,
                    statusMessage = if (it.language == AppLanguage.EN) "Subscription deleted" else "اشتراک حذف شد"
                )
            }
        } else {
            VpnStateManager.update {
                it.copy(
                    subscriptions = updated,
                    activeSubscriptionId = nextActive.id,
                    currentSubUrl = nextActive.url
                )
            }
            if (wasActive && (nextActive.url.startsWith("http://", true) || nextActive.url.startsWith("https://", true))) {
                loadSubscriptionUrl(nextActive.url)
            }
        }
    }

    private fun loadSubscriptionUrl(url: String) {
        if (!url.startsWith("http://", true) && !url.startsWith("https://", true)) {
            val isEn = VpnStateManager.state.value.language == AppLanguage.EN
            VpnStateManager.update {
                it.copy(statusMessage = if (isEn) "Manual config has no subscription URL" else "کانفیگ دستی لینک آپدیت ندارد")
            }
            return
        }
        lifecycleScope.launch {
            val isEn = VpnStateManager.state.value.language == AppLanguage.EN
            VpnStateManager.update {
                it.copy(statusMessage = if (isEn) "Syncing servers & HWID..." else "در حال دریافت سرورها و ثبت HWID...")
            }
            try {
                val (subInfo, servers) = repo.fetchSubscription(url, this@MainActivity)
                val sorted = repo.pingAllServers(servers, applicationContext)
                val subId = VpnStateManager.state.value.activeSubscriptionId
                var chosenServer: ServerProfile? = null
                VpnStateManager.update { state ->
                    val preferred = SubscriptionCacheStore.resolveActiveServer(
                        this@MainActivity,
                        sorted,
                        state.activeServer,
                        state.aiProOnly,
                        state.gamingOnly
                    )
                    chosenServer = preferred
                    state.copy(
                        currentSubUrl = url,
                        subscriptionInfo = subInfo,
                        servers = sorted,
                        activeServer = preferred,
                        statusMessage = if (isEn) "${sorted.size} servers ready" else "${sorted.size} سرور آماده اتصال"
                    )
                }
                SubscriptionCacheStore.saveServers(this@MainActivity, subId, sorted)
                SubscriptionCacheStore.saveSubInfo(this@MainActivity, subInfo)
                SubscriptionCacheStore.saveSelectedServer(this@MainActivity, chosenServer)
                TrafficAlertWorker.schedule(this@MainActivity, url)
                SubscriptionAutoUpdateWorker.schedule(this@MainActivity, replace = true)
                TrafficAlertWorker.evaluateAndNotify(this@MainActivity, subInfo)
            } catch (e: Exception) {
                VpnStateManager.update { state ->
                    val fallbackServers = state.servers.ifEmpty {
                        SubscriptionCacheStore.loadServers(this@MainActivity, state.activeSubscriptionId)
                    }
                    val fallbackActive = state.activeServer ?: SubscriptionCacheStore.resolveActiveServer(
                        this@MainActivity,
                        fallbackServers,
                        null,
                        state.aiProOnly,
                        state.gamingOnly
                    )
                    state.copy(
                        servers = fallbackServers,
                        activeServer = fallbackActive,
                        statusMessage = "${if (isEn) "Error" else "خطا"}: ${e.localizedMessage ?: "Invalid link"}"
                    )
                }
            }
        }
    }

    private fun openTelegramBot(username: String) {
        val clean = username.trim().removePrefix("@").ifBlank { "echopress_bot" }
        val tgIntent = Intent(Intent.ACTION_VIEW, Uri.parse("tg://resolve?domain=$clean"))
        runCatching { startActivity(tgIntent) }.onFailure { openExternalUrl("https://t.me/$clean") }
    }

    private fun openExternalUrl(url: String) {
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }

    private fun handleToggleAiPro() {
        val current = VpnStateManager.state.value
        val nextEnabled = !current.aiProOnly
        if (nextEnabled) {
            val aiServers = current.servers.filter { it.isAiPro() }
            if (aiServers.isEmpty()) {
                VpnStateManager.update {
                    it.copy(
                        aiProOnly = false,
                        statusMessage = if (it.language == AppLanguage.EN) "No AI Pro server found" else "سرور AI Pro یافت نشد"
                    )
                }
                return
            }
            val bestAi = aiServers.first()
            val isConnected = current.connectionState == ConnectionState.CONNECTED
            VpnStateManager.update { it.copy(aiProOnly = true, gamingOnly = false, activeServer = bestAi) }
            if (isConnected) dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT) else startVpnWithPermission()
        } else {
            VpnStateManager.update { it.copy(aiProOnly = false) }
        }
    }


    private fun handleToggleGaming() {
        val current = VpnStateManager.state.value
        val nextEnabled = !current.gamingOnly
        if (nextEnabled) {
            val gamingServers = current.servers.filter { it.isGaming() }
                .ifEmpty { current.servers.filter { it.protocol == VpnProtocol.WIREGUARD } }
            if (gamingServers.isEmpty()) {
                VpnStateManager.update {
                    it.copy(
                        gamingOnly = false,
                        statusMessage = if (it.language == AppLanguage.EN) "No Gaming WireGuard config found" else "کانفیگ گیمینگ وایرگارد یافت نشد"
                    )
                }
                return
            }
            val bestGaming = gamingServers.first()
            val isConnected = current.connectionState == ConnectionState.CONNECTED
            VpnStateManager.update {
                it.copy(
                    gamingOnly = true,
                    aiProOnly = false,
                    activeServer = bestGaming,
                    statusMessage = if (it.language == AppLanguage.EN) "Gaming Mode (${bestGaming.name})" else "حالت گیمینگ (${bestGaming.name})"
                )
            }
            if (isConnected) dispatchVpnAction(EcholicenseVpnService.ACTION_RECONNECT) else startVpnWithPermission()
        } else {
            VpnStateManager.update { it.copy(gamingOnly = false) }
        }
    }

    private fun handlePowerToggle() {
        val state = VpnStateManager.state.value
        if (state.connectionState == ConnectionState.CONNECTED || state.connectionState == ConnectionState.CONNECTING) {
            dispatchVpnAction(EcholicenseVpnService.ACTION_DISCONNECT)
            return
        }
        if (state.aiProOnly) {
            val bestAi = state.servers.firstOrNull { it.isAiPro() } ?: return
            if (state.activeServer?.isAiPro() != true) VpnStateManager.update { it.copy(activeServer = bestAi) }
        }
        if (VpnStateManager.state.value.activeServer == null) return
        startVpnWithPermission()
    }

    private fun startVpnWithPermission() {
        val prepareIntent = VpnService.prepare(this)
        if (prepareIntent != null) vpnPermissionLauncher.launch(prepareIntent)
        else dispatchVpnAction(EcholicenseVpnService.ACTION_CONNECT)
    }

    private fun dispatchVpnAction(action: String) {
        ContextCompat.startForegroundService(this, Intent(this, EcholicenseVpnService::class.java).setAction(action))
    }

    private fun runSmartPing() {
        lifecycleScope.launch {
            val currentState = VpnStateManager.state.value
            val current = currentState.servers
            val isEn = currentState.language == AppLanguage.EN
            if (current.isEmpty()) {
                VpnStateManager.update {
                    it.copy(statusMessage = if (isEn) "No configs to test" else "کانفیگی برای تست وجود ندارد")
                }
                return@launch
            }
            VpnStateManager.update {
                it.copy(
                    isPinging = true,
                    statusMessage = if (isEn) "Testing ping of all ${current.size} configs..." else "در حال تست پینگ ${current.size} کانفیگ..."
                )
            }
            val sorted = repo.pingAllServers(current, applicationContext)
            val fastest = sorted.firstOrNull { it.pingMs > 0 }
            VpnStateManager.update { state ->
                val activeNow = state.activeServer
                val nextActive = if (state.connectionState == ConnectionState.CONNECTED && activeNow != null) {
                    sorted.firstOrNull { it.id == activeNow.id } ?: activeNow
                } else if (state.aiProOnly) {
                    sorted.firstOrNull { it.isAiPro() } ?: sorted.firstOrNull()
                } else {
                    sorted.firstOrNull()
                }
                val doneMsg = if (fastest != null) {
                    if (isEn) "Ping done • Fastest: ${fastest.pingMs}ms" else "پینگ انجام شد • سریع‌ترین: ${fastest.pingMs}ms"
                } else {
                    if (isEn) "Ping finished (check internet)" else "تست پینگ انجام شد (اینترنت را چک کنید)"
                }
                state.copy(
                    isPinging = false,
                    servers = sorted,
                    activeServer = nextActive,
                    statusMessage = doneMsg
                )
            }
        }
    }

    private fun checkAppUpdate(silent: Boolean) {
        if (VpnStateManager.state.value.isDownloadingUpdate) return
        lifecycleScope.launch(Dispatchers.IO) {
            if (!silent) {
                VpnStateManager.update {
                    val isFa = it.language == AppLanguage.FA
                    it.copy(
                        isCheckingUpdate = true,
                        updateStatusText = if (isFa) "در حال بررسی آخرین نسخه..." else "Checking for updates..."
                    )
                }
            }
            val (info, errDetail) = AppUpdater.checkForUpdateDetailed(BuildConfig.VERSION_NAME, BuildConfig.BUILD_EPOCH, VpnStateManager.state.value.activeProbePort)
            if (info != null && info.hasUpdate) { AppUpdateNotifier.notifyIfNew(this@MainActivity, info) }
            VpnStateManager.update { st ->
                val isFa = st.language == AppLanguage.FA
                if (info == null) {
                    st.copy(
                        isCheckingUpdate = false,
                        updateStatusText = if (silent) st.updateStatusText else {
                            val d = if (errDetail.isNotBlank()) " ($errDetail)" else ""
                            if (isFa) "خطا در ارتباط با سرور آپدیت$d" else "Failed to reach update server$d"
                        }
                    )
                } else {
                    val msg = when {
                        info.hasUpdate -> if (isFa) "نسخه جدید ${info.latestTag} آماده نصب است" else "New update ${info.latestTag} is ready"
                        else -> if (isFa) "شما روی آخرین نسخه (${info.latestTag}) هستید" else "You are on the latest version (${info.latestTag})"
                    }
                    st.copy(
                        isCheckingUpdate = false,
                        updateAvailable = info.hasUpdate,
                        updateTag = info.latestTag,
                        updateUrl = info.downloadUrl,
                        updateFileName = info.fileName,
                        updateSizeMb = info.sizeMb,
                        updateStatusText = if (silent && !info.hasUpdate) "" else msg
                    )
                }
            }
        }
    }

    private fun downloadAndInstallUpdate() {
        val st = VpnStateManager.state.value
        val isFa = st.language == AppLanguage.FA
        if (st.updateUrl.isBlank()) {
            checkAppUpdate(silent = false)
            return
        }
        runCatching {
            val intent = android.content.Intent(
                android.content.Intent.ACTION_VIEW,
                android.net.Uri.parse(st.updateUrl)
            ).apply {
                addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
            VpnStateManager.update {
                it.copy(
                    updateStatusText = if (isFa) "دانلود در مرورگر آغاز شد" else "Download opened in browser"
                )
            }
        }.onFailure { e ->
            VpnStateManager.update {
                it.copy(
                    updateStatusText = if (isFa) "خطا در باز کردن لینک: ${e.message ?: "نامشخص"}" else "Failed to open link: ${e.message ?: "unknown"}"
                )
            }
        }
    }

    private fun openMockLocationSettings() {
        val devIntent = android.content.Intent(
            android.provider.Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS
        ).apply {
            addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        runCatching { startActivity(devIntent) }.onFailure {
            runCatching {
                startActivity(
                    android.content.Intent(
                        android.provider.Settings.ACTION_DEVICE_INFO_SETTINGS
                    ).apply {
                        addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                )
            }
        }
    }

    private fun handleDeepLinkIntent(intent: Intent?) {
        val data = intent?.data ?: return
        if (!data.scheme.equals("echolicense", ignoreCase = true)) return
        val rawUrl = data.getQueryParameter("url")
            ?: data.getQueryParameter("sub")
            ?: data.getQueryParameter("config")
            ?: data.fragment?.takeIf { it.startsWith("http", true) || it.contains("://") }
        val name = data.getQueryParameter("name").orEmpty().ifBlank {
            if (VpnStateManager.state.value.language == AppLanguage.FA) "اشتراک تلگرام" else "Telegram Plan"
        }
        if (!rawUrl.isNullOrBlank()) {
            intent.data = null
            handleAddSubscription(name, rawUrl.trim())
        }
    }
}
