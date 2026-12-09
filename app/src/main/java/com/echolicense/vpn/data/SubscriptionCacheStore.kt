package com.echolicense.vpn.data

import android.content.Context
import com.echolicense.vpn.worker.TrafficAlertWorker
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

object SubscriptionCacheStore {
    private const val KEY_CACHED_SERVERS_JSON = "cached_servers_v2_json"
    private const val KEY_CACHED_SERVERS_SUB_ID = "cached_servers_v2_sub_id"
    private const val KEY_CACHED_SUB_INFO_JSON = "cached_sub_info_v2_json"
    private const val KEY_SELECTED_SERVER_KEY = "selected_server_v2_key"

    private fun prefs(context: Context) =
        context.getSharedPreferences(TrafficAlertWorker.PREFS_NAME, Context.MODE_PRIVATE)

    fun saveServers(context: Context, subId: String?, servers: List<ServerProfile>) {
        val arr = JSONArray()
        servers.forEach { srv ->
            arr.put(
                JSONObject()
                    .put("id", srv.id)
                    .put("name", srv.name)
                    .put("protocol", srv.protocol.name)
                    .put("rawConfig", srv.rawConfig)
                    .put("host", srv.host)
                    .put("port", srv.port)
                    .put("pingMs", srv.pingMs)
            )
        }
        prefs(context).edit()
            .putString(KEY_CACHED_SERVERS_SUB_ID, subId ?: "manual")
            .putString(KEY_CACHED_SERVERS_JSON, arr.toString())
            .commit()
    }

    fun loadServers(context: Context, expectedSubId: String?): List<ServerProfile> {
        val p = prefs(context)
        val savedSubId = p.getString(KEY_CACHED_SERVERS_SUB_ID, null)
        if (expectedSubId != null && savedSubId != null && savedSubId != expectedSubId) {
            return emptyList()
        }
        val raw = p.getString(KEY_CACHED_SERVERS_JSON, null) ?: return emptyList()
        return runCatching {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val proto = runCatching { VpnProtocol.valueOf(o.getString("protocol")) }.getOrNull() ?: continue
                    val rawCfg = o.optString("rawConfig", "")
                    val host = o.optString("host", "")
                    if (rawCfg.isBlank() || host.isBlank()) continue
                    add(
                        ServerProfile(
                            id = o.optString("id").ifBlank { UUID.randomUUID().toString() },
                            name = o.optString("name", host),
                            protocol = proto,
                            rawConfig = rawCfg,
                            host = host,
                            port = o.optInt("port", 443),
                            pingMs = o.optInt("pingMs", -1)
                        )
                    )
                }
            }
        }.getOrDefault(emptyList())
    }

    fun saveSubInfo(context: Context, info: SubscriptionInfo) {
        val o = JSONObject()
            .put("subUrl", info.subUrl)
            .put("uploadBytes", info.uploadBytes)
            .put("downloadBytes", info.downloadBytes)
            .put("totalBytes", info.totalBytes)
            .put("expireTimestampSec", info.expireTimestampSec)
            .put("hasUserInfo", info.hasUserInfo)
        prefs(context).edit().putString(KEY_CACHED_SUB_INFO_JSON, o.toString()).commit()
    }

    fun loadSubInfo(context: Context): SubscriptionInfo? {
        val raw = prefs(context).getString(KEY_CACHED_SUB_INFO_JSON, null) ?: return null
        return runCatching {
            val o = JSONObject(raw)
            SubscriptionInfo(
                subUrl = o.optString("subUrl", ""),
                uploadBytes = o.optLong("uploadBytes", 0L),
                downloadBytes = o.optLong("downloadBytes", 0L),
                totalBytes = o.optLong("totalBytes", 0L),
                expireTimestampSec = o.optLong("expireTimestampSec", 0L),
                hasUserInfo = o.optBoolean("hasUserInfo", false)
            )
        }.getOrNull()
    }

    fun saveSelectedServer(context: Context, server: ServerProfile?) {
        if (server == null) return
        val key = "${server.protocol.name}|${server.name}|${server.host}|${server.port}"
        prefs(context).edit().putString(KEY_SELECTED_SERVER_KEY, key).commit()
    }

    fun clearAll(context: Context) {
        prefs(context).edit()
            .remove(KEY_CACHED_SERVERS_JSON)
            .remove(KEY_CACHED_SERVERS_SUB_ID)
            .remove(KEY_CACHED_SUB_INFO_JSON)
            .remove(KEY_SELECTED_SERVER_KEY)
            .commit()
    }

    fun resolveActiveServer(
        context: Context,
        servers: List<ServerProfile>,
        currentActive: ServerProfile?,
        aiProOnly: Boolean,
        gamingOnly: Boolean
    ): ServerProfile? {
        if (servers.isEmpty()) return null

        if (currentActive != null) {
            servers.firstOrNull {
                it.protocol == currentActive.protocol && it.name == currentActive.name &&
                    it.host == currentActive.host && it.port == currentActive.port
            }?.let { return it }
            servers.firstOrNull {
                it.protocol == currentActive.protocol && it.name == currentActive.name
            }?.let { return it }
            servers.firstOrNull {
                it.protocol == currentActive.protocol && it.host == currentActive.host && it.port == currentActive.port
            }?.let { return it }
        }

        val savedKey = prefs(context).getString(KEY_SELECTED_SERVER_KEY, null)
        if (!savedKey.isNullOrBlank()) {
            val parts = savedKey.split("|")
            if (parts.size >= 4) {
                val proto = parts[0]
                val port = parts.last().toIntOrNull() ?: -1
                val host = parts[parts.size - 2]
                val name = parts.subList(1, parts.size - 2).joinToString("|")
                servers.firstOrNull {
                    it.protocol.name == proto && it.name == name && it.host == host && it.port == port
                }?.let { return it }
                servers.firstOrNull {
                    it.protocol.name == proto && it.name == name
                }?.let { return it }
                servers.firstOrNull {
                    it.protocol.name == proto && it.host == host && it.port == port
                }?.let { return it }
            }
        }

        return when {
            gamingOnly -> servers.firstOrNull { it.isGaming() }
                ?: servers.firstOrNull { it.protocol == VpnProtocol.WIREGUARD }
                ?: servers.firstOrNull()
            aiProOnly -> servers.firstOrNull { it.isAiPro() } ?: servers.firstOrNull()
            else -> servers.firstOrNull()
        }
    }
}
