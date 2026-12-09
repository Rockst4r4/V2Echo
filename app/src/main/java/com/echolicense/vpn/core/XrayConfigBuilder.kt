package com.echolicense.vpn.core

import android.util.Base64
import com.echolicense.vpn.data.DnsProvider
import com.echolicense.vpn.data.MuxConfig
import com.echolicense.vpn.data.ServerProfile
import com.echolicense.vpn.data.VpnProtocol
import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.net.URLDecoder

object XrayConfigBuilder {

    private val IPV4_REGEX = Regex("""^\d{1,3}(\.\d{1,3}){3}$""")

    private fun buildAiDomainsArray(hasAiGeoFile: Boolean): JSONArray {
        val arr = JSONArray()
        if (hasAiGeoFile) {
            listOf(
                "ext:geosite_ai.dat:category-ai-!cn",
                "ext:geosite_ai.dat:google-gemini",
                "ext:geosite_ai.dat:google-deepmind",
                "ext:geosite_ai.dat:openai",
                "ext:geosite_ai.dat:anthropic",
                "ext:geosite_ai.dat:binance",
                "ext:geosite_ai.dat:okx"
            ).forEach { arr.put(it) }
        }
        listOf(
            "domain:gemini.google.com",
            "domain:bard.google.com",
            "domain:aistudio.google.com",
            "domain:makersuite.google.com",
            "domain:generativelanguage.googleapis.com",
            "domain:ai.google.dev",
            "domain:deepmind.google",
            "domain:deepmind.com",
            "domain:alkalimakersuite-pa.clients6.google.com",
            "domain:robinfrontend-pa.clients6.google.com",
            "domain:proactivebackend-pa.clients6.google.com",
            "domain:waa-pa.clients6.google.com",
            "domain:geller-pa.googleapis.com",
            "domain:clients6.google.com",
            "domain:ogs.google.com",
            "domain:openai.com",
            "domain:chatgpt.com",
            "domain:oaistatic.com",
            "domain:oaiusercontent.com",
            "domain:anthropic.com",
            "domain:claude.ai",
            "domain:perplexity.ai",
            "domain:x.ai",
            "domain:grok.com",
            "domain:copilot.microsoft.com",
            "domain:cursor.com",
            "domain:cursor.sh",
            "domain:binance.com",
            "domain:bybit.com",
            "domain:okx.com"
        ).forEach { arr.put(it) }
        return arr
    }

    fun buildConfigJson(
        profile: ServerProfile,
        primaryDns: DnsProvider,
        enableIranSplit: Boolean,
        enableAdBlocker: Boolean,
        mtu: Int,
        muxConfig: MuxConfig,
        hasGeoFiles: Boolean,
        probePort: Int = 0,
        aiFallbackProfile: ServerProfile? = null,
        hasAiGeoFile: Boolean = false
    ): String {
        val root = JSONObject()
        root.put("log", JSONObject().put("loglevel", "none"))
        root.put(
            "policy",
            JSONObject()
                .put(
                    "levels",
                    JSONObject().put(
                        "8",
                        JSONObject()
                            .put("connIdle", 300)
                            .put("downlinkOnly", 1)
                            .put("handshake", 4)
                            .put("uplinkOnly", 1)
                    )
                )
                .put(
                    "system",
                    JSONObject()
                        .put("statsOutboundUplink", false)
                        .put("statsOutboundDownlink", false)
                )
        )

        val dnsServers = JSONArray()
        if (aiFallbackProfile != null && aiFallbackProfile.id != profile.id &&
            aiFallbackProfile.host.isNotBlank() && !IPV4_REGEX.matches(aiFallbackProfile.host) && !aiFallbackProfile.host.contains(":")
        ) {
            dnsServers.put(
                JSONObject()
                    .put("address", "localhost")
                    .put("domains", JSONArray().put("full:${aiFallbackProfile.host}"))
            )
        }
        if (profile.host.isNotBlank() && !IPV4_REGEX.matches(profile.host) && !profile.host.contains(":")) {
            dnsServers.put(
                JSONObject()
                    .put("address", "localhost")
                    .put("domains", JSONArray().put("full:${profile.host}"))
            )
        }
        if (enableIranSplit) {
            val irDomains = JSONArray().put("domain:ir")
            if (hasGeoFiles) irDomains.put("geosite:ir")
            dnsServers.put(
                JSONObject()
                    .put("address", SmartDnsManager.IRAN_DIRECT_DNS)
                    .put("domains", irDomains)
            )
        }

        val addedDns = linkedSetOf<String>()
        if (SmartDnsManager.isValidIpv4(primaryDns.ipv4)) {
            addedDns.add(primaryDns.ipv4)
        } else if (primaryDns.dohUrl.isNotBlank()) {
            addedDns.add(primaryDns.dohUrl)
        }
        addedDns.add("1.1.1.1")
        addedDns.add("8.8.8.8")
        addedDns.add("tcp://1.1.1.1")
        addedDns.forEach { dnsServers.put(it) }

        if (aiFallbackProfile != null && aiFallbackProfile.id != profile.id) {
            dnsServers.put(
                JSONObject()
                    .put("address", "8.8.4.4")
                    .put("domains", buildAiDomainsArray(hasAiGeoFile))
            )
        }

        root.put(
            "dns",
            JSONObject()
                .put("servers", dnsServers)
                .put("queryStrategy", "UseIPv4")
        )

        val safeMtu = mtu.coerceIn(1200, 1500)
        val tunInbound = JSONObject()
            .put("tag", "tun")
            .put("port", 0)
            .put("protocol", "tun")
            .put(
                "settings",
                JSONObject()
                    .put("name", "xray0")
                    .put("mtu", safeMtu)
                    .put("userLevel", 8)
            )
            .put(
                "sniffing",
                JSONObject()
                    .put("enabled", true)
                    .put("destOverride", JSONArray().put("http").put("tls").put("quic"))
                    .put("routeOnly", false)
            )
        val inbounds = JSONArray().put(tunInbound)
        if (probePort > 0) {
            inbounds.put(
                JSONObject()
                    .put("tag", "probe-http")
                    .put("listen", "127.0.0.1")
                    .put("port", probePort)
                    .put("protocol", "http")
                    .put("settings", JSONObject())
            )
        }
        root.put("inbounds", inbounds)

        val outbounds = JSONArray()
        val proxyOutbound = when (profile.protocol) {
            VpnProtocol.WIREGUARD -> buildWireGuardOutbound(profile, safeMtu)
            VpnProtocol.VMESS -> buildVmessOutbound(profile)
            VpnProtocol.VLESS, VpnProtocol.TROJAN -> buildUriOutbound(profile, muxConfig.enabled)
            VpnProtocol.SHADOWSOCKS -> buildShadowsocksOutbound(profile)
        }

        if (muxConfig.enabled && profile.protocol != VpnProtocol.WIREGUARD && profile.protocol != VpnProtocol.SHADOWSOCKS) {
            proxyOutbound.put(
                "mux",
                JSONObject()
                    .put("enabled", true)
                    .put("concurrency", muxConfig.concurrency.coerceIn(1, 64))
                    .put("xudpConcurrency", muxConfig.xudpConcurrency.coerceIn(1, 64))
                    .put("xudpProxyUDP443", muxConfig.xudpProxyUDP443)
            )
        }

        outbounds.put(proxyOutbound)
        val useAiRoute = aiFallbackProfile != null && aiFallbackProfile.id != profile.id
        if (useAiRoute && aiFallbackProfile != null) {
            val aiOutbound = when (aiFallbackProfile.protocol) {
                VpnProtocol.WIREGUARD -> buildWireGuardOutbound(aiFallbackProfile, safeMtu)
                VpnProtocol.VMESS -> buildVmessOutbound(aiFallbackProfile)
                VpnProtocol.VLESS, VpnProtocol.TROJAN -> buildUriOutbound(aiFallbackProfile, false)
                VpnProtocol.SHADOWSOCKS -> buildShadowsocksOutbound(aiFallbackProfile)
            }
            aiOutbound.put("tag", "ai-proxy")
            outbounds.put(aiOutbound)
        }
        outbounds.put(
            JSONObject()
                .put("tag", "direct")
                .put("protocol", "freedom")
                .put("settings", JSONObject().put("domainStrategy", "UseIPv4"))
        )
        outbounds.put(JSONObject().put("tag", "dns-out").put("protocol", "dns"))
        outbounds.put(JSONObject().put("tag", "block").put("protocol", "blackhole"))
        root.put("outbounds", outbounds)

        val rules = JSONArray()
        rules.put(
            JSONObject()
                .put("type", "field")
                .put("inboundTag", JSONArray().put("tun"))
                .put("port", 53)
                .put("outboundTag", "dns-out")
        )

        if (enableIranSplit && SmartDnsManager.isValidIpv4(SmartDnsManager.IRAN_DIRECT_DNS)) {
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("ip", JSONArray().put("${SmartDnsManager.IRAN_DIRECT_DNS}/32"))
                    .put("outboundTag", "direct")
            )
        }

        if (profile.protocol != VpnProtocol.WIREGUARD && profile.isAiPro()) {
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("network", "udp")
                    .put("port", 443)
                    .put("domain", buildAiDomainsArray(hasAiGeoFile))
                    .put("outboundTag", "block")
            )
        }

        rules.put(
            JSONObject()
                .put("type", "field")
                .put(
                    "ip",
                    JSONArray()
                        .put("10.10.34.34/32")
                        .put("10.10.34.35/32")
                        .put("10.10.34.36/32")
                )
                .put("outboundTag", "block")
        )

        rules.put(
            JSONObject()
                .put("type", "field")
                .put(
                    "domain",
                    JSONArray()
                        .put("domain:whatsapp.net")
                        .put("domain:whatsapp.com")
                        .put("domain:wa.me")
                        .put("domain:whatsapp.org")
                )
                .put("outboundTag", "proxy")
        )

        val privateIps = if (hasGeoFiles) {
            JSONArray().put("geoip:private")
        } else {
            JSONArray()
                .put("10.0.0.0/8")
                .put("127.0.0.0/8")
                .put("172.16.0.0/12")
                .put("192.168.0.0/16")
        }
        rules.put(
            JSONObject()
                .put("type", "field")
                .put("ip", privateIps)
                .put("outboundTag", "direct")
        )

        if (enableIranSplit) {
            val irDomains = JSONArray().put("domain:ir")
            if (hasGeoFiles) irDomains.put("geosite:ir")
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("domain", irDomains)
                    .put("outboundTag", "direct")
            )
            if (hasGeoFiles) {
                rules.put(
                    JSONObject()
                        .put("type", "field")
                        .put("ip", JSONArray().put("geoip:ir"))
                        .put("outboundTag", "direct")
                )
            }
        }

        if (enableAdBlocker) {
            val adDomains = JSONArray()
                .put("domain:admob.com")
                .put("domain:unityads.unity3d.com")
                .put("domain:applovin.com")
                .put("domain:vungle.com")
                .put("domain:chartboost.com")
                .put("domain:adcolony.com")
                .put("domain:inmobi.com")
                .put("domain:tapjoy.com")
                .put("domain:ironsrc.com")
                .put("domain:startappservice.com")
                .put("domain:popads.net")
                .put("domain:popcash.net")
                .put("domain:propellerads.com")
                .put("domain:yandexadexchange.net")
                .put("domain:an.yandex.ru")
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("domain", adDomains)
                    .put("outboundTag", "block")
            )
        }

        if (useAiRoute) {
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("ip", JSONArray().put("8.8.4.4/32"))
                    .put("outboundTag", "ai-proxy")
            )
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("network", "udp")
                    .put("port", 443)
                    .put("domain", buildAiDomainsArray(hasAiGeoFile))
                    .put("outboundTag", "block")
            )
            rules.put(
                JSONObject()
                    .put("type", "field")
                    .put("domain", buildAiDomainsArray(hasAiGeoFile))
                    .put("outboundTag", "ai-proxy")
            )
        }

        root.put(
            "routing",
            JSONObject()
                .put("domainStrategy", "AsIs")
                .put("rules", rules)
        )

        return root.toString(2)
    }

    private fun buildWireGuardOutbound(profile: ServerProfile, mtu: Int): JSONObject {
        var section = ""
        var secretKey = ""
        val addresses = mutableListOf<String>()
        var publicKey = ""
        var preSharedKey = ""
        var endpoint = ""
        var keepAlive = 25
        var reservedRaw = ""

        for (rawLine in profile.rawConfig.lines()) {
            val line = rawLine.substringBefore("#").substringBefore(";").trim()
            if (line.isEmpty()) continue
            if (line.startsWith("[") && line.endsWith("]")) {
                section = line.lowercase()
                continue
            }
            val parts = line.split("=", limit = 2)
            if (parts.size != 2) continue
            val key = parts[0].trim().lowercase()
            val value = parts[1].trim()

            when (section) {
                "[interface]" -> when (key) {
                    "privatekey" -> secretKey = value
                    "address" -> value.split(",").map { it.trim() }.filter { it.isNotEmpty() }.forEach(addresses::add)
                    "reserved" -> reservedRaw = value
                }
                "[peer]" -> when (key) {
                    "publickey" -> publicKey = value
                    "presharedkey" -> preSharedKey = value
                    "endpoint" -> endpoint = value
                    "persistentkeepalive" -> keepAlive = value.toIntOrNull() ?: 25
                    "reserved" -> if (reservedRaw.isBlank()) reservedRaw = value
                }
            }
        }

        if (secretKey.isBlank() || publicKey.isBlank()) {
            throw IllegalArgumentException("WireGuard PrivateKey or PublicKey is missing.")
        }
        if (endpoint.isBlank()) {
            endpoint = if (profile.host.contains(":")) "[${profile.host}]:${profile.port}" else "${profile.host}:${profile.port}"
        }
        if (addresses.isEmpty()) addresses.add("10.0.0.2/32")

        val peer = JSONObject()
            .put("publicKey", publicKey)
            .put("endpoint", endpoint)
            .put("keepAlive", keepAlive.coerceAtLeast(10))
            .put("allowedIPs", JSONArray().put("0.0.0.0/0").put("::/0"))
        if (preSharedKey.isNotBlank()) peer.put("preSharedKey", preSharedKey)

        val settings = JSONObject()
            .put("secretKey", secretKey)
            .put("address", JSONArray(addresses))
            .put("peers", JSONArray().put(peer))
            .put("mtu", mtu)
            .put("kernelMode", false)
            .put("domainStrategy", "ForceIPv4")

        parseReservedBytes(reservedRaw)?.let { bytes ->
            settings.put("reserved", JSONArray(bytes))
        }

        return JSONObject()
            .put("tag", "proxy")
            .put("protocol", "wireguard")
            .put("settings", settings)
    }

    private fun parseReservedBytes(raw: String): List<Int>? {
        val cleaned = raw.trim().removePrefix("[").removeSuffix("]").trim()
        if (cleaned.isEmpty()) return null
        if (cleaned.contains(",")) {
            val nums = cleaned.split(",").mapNotNull { it.trim().toIntOrNull() }
            if (nums.size == 3 && nums.all { it in 0..255 }) return nums
        }
        return try {
            val bytes = Base64.decode(cleaned, Base64.DEFAULT)
            if (bytes.size == 3) bytes.map { it.toInt() and 0xFF } else null
        } catch (_: Exception) {
            null
        }
    }

    private fun buildVmessOutbound(profile: ServerProfile): JSONObject {
        val b64 = profile.rawConfig.removePrefix("vmess://").trim()
        val vmess = JSONObject(String(Base64.decode(b64, Base64.DEFAULT)))
        val network = vmess.optString("net", "tcp")
        val tls = vmess.optString("tls", "none")
        val hostHeader = vmess.optString("host", profile.host)
        val path = vmess.optString("path", "/")
        val sni = vmess.optString("sni", hostHeader).ifBlank { profile.host }

        val streamSettings = JSONObject()
            .put("network", network)
            .put("security", if (tls == "tls") "tls" else "none")

        if (tls == "tls") {
            streamSettings.put(
                "tlsSettings",
                JSONObject()
                    .put("serverName", sni)
                    .put("fingerprint", vmess.optString("fp", "chrome").ifBlank { "chrome" })
                    .put("allowInsecure", false)
            )
        }
        when (network) {
            "ws" -> streamSettings.put(
                "wsSettings",
                JSONObject().put("path", path).put("headers", JSONObject().put("Host", hostHeader))
            )
            "grpc" -> streamSettings.put("grpcSettings", JSONObject().put("serviceName", path))
            "httpupgrade" -> streamSettings.put(
                "httpupgradeSettings",
                JSONObject().put("path", path).put("host", hostHeader)
            )
            "xhttp", "splithttp" -> streamSettings.put(
                "xhttpSettings",
                JSONObject().put("path", path).put("host", hostHeader)
            )
        }

        val user = JSONObject()
            .put("id", vmess.optString("id"))
            .put("alterId", vmess.optInt("aid", 0))
            .put("security", vmess.optString("scy", "auto"))

        return JSONObject()
            .put("tag", "proxy")
            .put("protocol", "vmess")
            .put("streamSettings", streamSettings)
            .put(
                "settings",
                JSONObject().put(
                    "vnext",
                    JSONArray().put(
                        JSONObject()
                            .put("address", profile.host)
                            .put("port", profile.port)
                            .put("users", JSONArray().put(user))
                    )
                )
            )
    }

    private fun decodeSsBase64(raw: String): String {
        val unq = runCatching { URLDecoder.decode(raw, "UTF-8") }.getOrDefault(raw)
        val cleaned = unq
            .replace("-", "+")
            .replace("_", "/")
            .replace("\n", "")
            .replace("\r", "")
            .trim()
        val padLen = (4 - cleaned.length % 4) % 4
        return String(Base64.decode(cleaned + "=".repeat(padLen), Base64.DEFAULT), Charsets.UTF_8)
    }

    private fun parseSsHostPort(raw: String, fallbackHost: String, fallbackPort: Int): Pair<String, Int> {
        val cleaned = raw.trim().trimEnd('/')
        if (cleaned.startsWith("[") && cleaned.contains("]:")) {
            val h = cleaned.substringAfter("[").substringBefore("]:")
            val p = cleaned.substringAfter("]:").toIntOrNull() ?: fallbackPort
            return h to p
        }
        val idx = cleaned.lastIndexOf(':')
        if (idx > 0) {
            val h = cleaned.substring(0, idx)
            val p = cleaned.substring(idx + 1).toIntOrNull() ?: fallbackPort
            return h to p
        }
        return (cleaned.ifBlank { fallbackHost }) to fallbackPort
    }

    private fun buildShadowsocksOutbound(profile: ServerProfile): JSONObject {
        val base = profile.rawConfig.substringBefore("#").trim()
        val body = base.substringAfter("://", "").substringBefore("?").trimEnd('/')

        val creds: String
        val hostPortRaw: String
        val atIdx = body.lastIndexOf('@')
        if (atIdx > 0) {
            val userInfo = body.substring(0, atIdx)
            hostPortRaw = body.substring(atIdx + 1)
            val unq = runCatching { URLDecoder.decode(userInfo, "UTF-8") }.getOrDefault(userInfo)
            creds = if (unq.contains(":")) unq else decodeSsBase64(userInfo)
        } else {
            val decoded = decodeSsBase64(body)
            val decAt = decoded.lastIndexOf('@')
            if (decAt <= 0) throw IllegalArgumentException("Invalid Shadowsocks URI")
            creds = decoded.substring(0, decAt)
            hostPortRaw = decoded.substring(decAt + 1)
        }

        val colonIdx = creds.indexOf(':')
        if (colonIdx <= 0) throw IllegalArgumentException("Invalid Shadowsocks credentials")
        val method = creds.substring(0, colonIdx).trim()
        val password = creds.substring(colonIdx + 1)
        val (host, port) = parseSsHostPort(hostPortRaw, profile.host, profile.port)

        val serverObj = JSONObject()
            .put("address", host)
            .put("port", port)
            .put("method", method)
            .put("password", password)
            .put("uot", false)

        return JSONObject()
            .put("tag", "proxy")
            .put("protocol", "shadowsocks")
            .put("settings", JSONObject().put("servers", JSONArray().put(serverObj)))
    }

    private fun buildUriOutbound(profile: ServerProfile, muxEnabled: Boolean): JSONObject {
        val baseUri = profile.rawConfig.substringBefore("#").replace(" ", "%20")
        val uri = URI(baseUri)
        val params = (uri.rawQuery ?: "").split("&").mapNotNull { kv ->
            val p = kv.split("=", limit = 2)
            if (p.size == 2) {
                val v = runCatching { URLDecoder.decode(p[1], "UTF-8") }.getOrDefault(p[1])
                p[0] to v
            } else null
        }.toMap()

        val network = params["type"] ?: "tcp"
        val security = params["security"] ?: "none"
        val userSecret = runCatching { URLDecoder.decode(uri.userInfo ?: "", "UTF-8") }.getOrDefault(uri.userInfo ?: "")

        val streamSettings = JSONObject()
            .put("network", network)
            .put("security", security)

        if (security == "reality") {
            streamSettings.put(
                "realitySettings",
                JSONObject()
                    .put("serverName", params["sni"] ?: "")
                    .put("fingerprint", params["fp"] ?: "chrome")
                    .put("publicKey", params["pbk"] ?: "")
                    .put("shortId", params["sid"] ?: "")
                    .put("spiderX", params["spx"] ?: "/")
            )
        } else if (security == "tls") {
            val tlsObj = JSONObject()
                .put("serverName", params["sni"] ?: profile.host)
                .put("fingerprint", params["fp"] ?: "chrome")
                .put("allowInsecure", params["allowInsecure"] == "1" || params["insecure"] == "1")
            params["alpn"]?.takeIf { it.isNotBlank() }?.let { rawAlpn ->
                val arr = JSONArray()
                rawAlpn.split(",").map { it.trim() }.filter { it.isNotEmpty() }.forEach(arr::put)
                if (arr.length() > 0) tlsObj.put("alpn", arr)
            }
            streamSettings.put("tlsSettings", tlsObj)
        }

        when (network) {
            "ws" -> streamSettings.put(
                "wsSettings",
                JSONObject()
                    .put("path", params["path"] ?: "/")
                    .put("headers", JSONObject().put("Host", params["host"] ?: profile.host))
            )
            "grpc" -> streamSettings.put(
                "grpcSettings",
                JSONObject()
                    .put("serviceName", params["serviceName"] ?: "")
                    .put("multiMode", params["mode"] == "multi")
            )
            "httpupgrade" -> streamSettings.put(
                "httpupgradeSettings",
                JSONObject()
                    .put("path", params["path"] ?: "/")
                    .put("host", params["host"] ?: profile.host)
            )
            "xhttp", "splithttp" -> streamSettings.put(
                "xhttpSettings",
                JSONObject()
                    .put("path", params["path"] ?: "/")
                    .put("host", params["host"] ?: profile.host)
                    .put("mode", params["mode"] ?: "auto")
            )
        }

        val outbound = JSONObject()
            .put("tag", "proxy")
            .put("streamSettings", streamSettings)

        if (profile.protocol == VpnProtocol.TROJAN) {
            outbound.put("protocol", "trojan").put(
                "settings",
                JSONObject().put(
                    "servers",
                    JSONArray().put(
                        JSONObject()
                            .put("address", profile.host)
                            .put("port", profile.port)
                            .put("password", userSecret)
                    )
                )
            )
        } else {
            val user = JSONObject()
                .put("id", userSecret)
                .put("encryption", params["encryption"] ?: "none")
            val rawFlow = params["flow"]?.trim().orEmpty()
            if (rawFlow.isNotBlank() && !(muxEnabled && rawFlow.contains("vision", ignoreCase = true))) {
                user.put("flow", rawFlow)
            }

            outbound.put("protocol", "vless").put(
                "settings",
                JSONObject().put(
                    "vnext",
                    JSONArray().put(
                        JSONObject()
                            .put("address", profile.host)
                            .put("port", profile.port)
                            .put("users", JSONArray().put(user))
                    )
                )
            )
        }
        return outbound
    }
}
