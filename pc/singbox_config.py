# --- Null-Safe Helpers for VMess & Sing-box Config Builder ---
import json as _stdlib_json

def _echo_nn(val, default):
    return default if val is None else val

class _EchoNullSafeJson:
    @staticmethod
    def _strip_none(obj):
        if isinstance(obj, dict):
            return {k: _EchoNullSafeJson._strip_none(v) for k, v in obj.items() if v is not None}
        if isinstance(obj, list):
            return [_EchoNullSafeJson._strip_none(x) for x in obj if x is not None]
        return obj

    def loads(self, *args, **kwargs):
        return self._strip_none(_stdlib_json.loads(*args, **kwargs))

    def __getattr__(self, name):
        return getattr(_stdlib_json, name)

json = _EchoNullSafeJson()
# -------------------------------------------------------------

import sys
import base64
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")

AD_DOMAIN_SUFFIXES = [
    "admob.com",
    "unityads.unity3d.com",
    "applovin.com",
    "vungle.com",
    "chartboost.com",
    "adcolony.com",
    "inmobi.com",
    "tapjoy.com",
    "ironsrc.com",
    "startappservice.com",
    "popads.net",
    "popcash.net",
    "propellerads.com",
    "yandexadexchange.net",
    "an.yandex.ru",
]

IRAN_EXTRA_SUFFIXES = [
    ".ir",
    "digikala.com",
    "aparat.com",
    "filimo.com",
    "namava.ir",
    "telewebion.com",
    "varzesh3.com",
    "torob.com",
    "divar.ir",
    "snapp.ir",
    "tapsi.ir",
    "cafebazaar.ir",
    "myket.ir",
    "blubank.com",
    "shaparak.ir",
    "nobitex.ir",
    "shecan.ir",
    "rubika.ir",
    "eitaa.com",
    "bale.ai",
]


def _ensure_cidr(addr: str) -> str:
    addr = addr.strip()
    if "/" in addr:
        return addr
    return f"{addr}/128" if ":" in addr else f"{addr}/32"


def _parse_reserved(raw: str):
    cleaned = raw.strip().lstrip("[").rstrip("]").strip()
    if not cleaned:
        return None
    if "," in cleaned:
        nums = [int(x.strip()) for x in cleaned.split(",") if x.strip().isdigit()]
        if len(nums) == 3 and all(0 <= n <= 255 for n in nums):
            return nums
    try:
        b = base64.b64decode(cleaned)
        if len(b) == 3:
            return list(b)
    except Exception:
        pass
    return None


def _parse_ss_uri(raw: str, fallback_host: str, fallback_port: int) -> tuple[str, str, str, int, str, str]:
    base = raw.split("#", 1)[0].strip()
    body = base.split("://", 1)[1].strip()
    query_str = ""
    if "?" in body:
        body, query_str = body.split("?", 1)
    body = body.rstrip("/")

    def _b64(val: str) -> str:
        c = unquote(val.strip()).replace("-", "+").replace("_", "/")
        c = "".join(c.split())
        pad = "=" * ((4 - len(c) % 4) % 4)
        return base64.b64decode(c + pad).decode("utf-8")

    if "@" in body:
        userinfo, host_port = body.rsplit("@", 1)
        ui_unquoted = unquote(userinfo)
        creds = ui_unquoted if ":" in ui_unquoted else _b64(userinfo)
    else:
        decoded = _b64(body)
        creds, host_port = decoded.rsplit("@", 1)

    method, password = creds.split(":", 1)
    host_port = host_port.rstrip("/")
    host, port = fallback_host, int(fallback_port)
    if host_port.startswith("[") and "]:" in host_port:
        host, p_str = host_port[1:].split("]:", 1)
        port = int(p_str)
    elif ":" in host_port:
        host, p_str = host_port.rsplit(":", 1)
        port = int(p_str)
    elif host_port:
        host = host_port

    plugin_name, plugin_opts = "", ""
    if query_str:
        params = {k.lower(): unquote(v[0]) for k, v in parse_qs(query_str).items() if v}
        plugin_raw = _echo_nn(params.get("plugin"), "").strip()
        if plugin_raw:
            parts = plugin_raw.split(";", 1)
            plugin_name = parts[0].strip()
            plugin_opts = parts[1].strip() if len(parts) > 1 else ""

    return method.strip(), password, host, port, plugin_name, plugin_opts


def build_outbound(profile: dict, mtu: int, mux_cfg: dict) -> dict:
    if not isinstance(profile, dict): raise ValueError("Invalid server profile")
    profile = {_k: _v for _k, _v in profile.items() if _v is not None}
    profile.setdefault("rawConfig", "")
    profile.setdefault("name", "Server")
    profile.setdefault("protocol", "")
    profile.setdefault("host", "")
    profile.setdefault("port", 443)
    if not str(profile.get("rawConfig") or "").strip(): raise ValueError("Missing server rawConfig")
    mux_cfg = mux_cfg if isinstance(mux_cfg, dict) else {}
    mtu = int(mtu or 1400)
    proto = profile["protocol"].upper()
    raw = profile["rawConfig"]

    if proto == "WIREGUARD":
        section = ""
        priv_key, pub_key, psk, endpoint, reserved_raw = "", "", "", "", ""
        addresses = []
        for line in raw.splitlines():
            line = line.split("#", 1)[0].split(";", 1)[0].strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line.lower()
                continue
            if "=" not in line:
                continue
            k, v = [x.strip() for x in line.split("=", 1)]
            kl = k.lower()
            if section == "[interface]":
                if kl == "privatekey":
                    priv_key = v
                elif kl == "address":
                    addresses.extend([_ensure_cidr(a) for a in v.split(",") if a.strip()])
                elif kl == "reserved":
                    reserved_raw = v
            elif section == "[peer]":
                if kl == "publickey":
                    pub_key = v
                elif kl == "presharedkey":
                    psk = v
                elif kl == "endpoint":
                    endpoint = v
                elif kl == "reserved" and not reserved_raw:
                    reserved_raw = v

        host = profile["host"]
        port = int(profile["port"])
        if endpoint:
            if endpoint.startswith("[") and "]:" in endpoint:
                host, p = endpoint[1:].split("]:", 1)
                port = int(p)
            elif ":" in endpoint:
                host, p = endpoint.rsplit(":", 1)
                port = int(p)

        out = {
            "type": "wireguard",
            "tag": "proxy",
            "server": host,
            "server_port": port,
            "local_address": addresses or ["10.0.0.2/32"],
            "private_key": priv_key,
            "peer_public_key": pub_key,
            "mtu": max(1200, min(1500, int(mtu))),
        }
        if psk:
            out["pre_shared_key"] = psk
        res_bytes = _parse_reserved(reserved_raw)
        if res_bytes:
            out["reserved"] = res_bytes
        return out

    if proto == "SHADOWSOCKS":
        method, password, host, port, plugin_name, plugin_opts = _parse_ss_uri(
            raw, profile["host"], int(profile["port"])
        )
        out = {
            "type": "shadowsocks",
            "tag": "proxy",
            "server": host,
            "server_port": port,
            "method": method,
            "password": password,
        }
        if plugin_name:
            out["plugin"] = plugin_name
            if plugin_opts:
                out["plugin_opts"] = plugin_opts
        return out

    if proto == "VMESS":
        b64 = raw.replace("vmess://", "", 1).strip()
        pad = "=" * ((4 - len(b64) % 4) % 4)
        obj = json.loads(base64.b64decode(b64 + pad).decode("utf-8"))
        aid_raw = str(obj.get("aid") or "0").strip()
        out = {
            "type": "vmess",
            "tag": "proxy",
            "server": str(obj.get("add") or profile["host"]),
            "server_port": int(str(obj.get("port") or profile["port"])),
            "uuid": str(obj.get("id") or ""),
            "security": str(obj.get("scy") or "auto") or "auto",
            "alter_id": int(aid_raw) if aid_raw.isdigit() else 0,
        }
        net = (obj.get("net") or "tcp").lower()
        tls = (obj.get("tls") or "").lower()
        host_hdr = obj.get("host") or out["server"]
        path = obj.get("path") or "/"
        sni = obj.get("sni") or host_hdr
        if tls == "tls":
            out["tls"] = {"enabled": True, "server_name": sni, "utls": {"enabled": True, "fingerprint": "chrome"}}
        if net == "ws":
            out["transport"] = {"type": "ws", "path": path, "headers": {"Host": host_hdr}}
        elif net == "grpc":
            out["transport"] = {"type": "grpc", "service_name": path}
        elif net == "httpupgrade":
            out["transport"] = {"type": "httpupgrade", "path": path, "host": host_hdr}
        if mux_cfg.get("enabled"):
            out["multiplex"] = {
                "enabled": True,
                "protocol": "h2mux",
                "max_connections": int(_echo_nn(mux_cfg.get("concurrency"), 8)),
                "min_streams": 4,
            }
        return out

    base = raw.split("#", 1)[0].replace(" ", "%20")
    u = urlparse(base)
    params = {k.lower(): unquote(v[0]) for k, v in parse_qs(u.query).items() if v}
    secret = unquote(u.username or "")
    net = _echo_nn(params.get("type"), "tcp").lower()
    sec = _echo_nn(params.get("security"), "none").lower()
    host = u.hostname or profile["host"]
    port = u.port or int(profile["port"])

    if proto == "TROJAN":
        out = {
            "type": "trojan",
            "tag": "proxy",
            "server": host,
            "server_port": port,
            "password": secret,
        }
    else:
        out = {
            "type": "vless",
            "tag": "proxy",
            "server": host,
            "server_port": port,
            "uuid": secret,
        }
        flow = _echo_nn(params.get("flow"), "").strip()
        if flow and not (mux_cfg.get("enabled") and "vision" in flow.lower()):
            out["flow"] = flow

    if sec == "reality":
        out["tls"] = {
            "enabled": True,
            "server_name": _echo_nn(params.get("sni"), ""),
            "utls": {"enabled": True, "fingerprint": _echo_nn(params.get("fp"), "chrome") or "chrome"},
            "reality": {
                "enabled": True,
                "public_key": _echo_nn(params.get("pbk"), ""),
                "short_id": _echo_nn(params.get("sid"), ""),
            },
        }
    elif sec == "tls":
        out["tls"] = {
            "enabled": True,
            "server_name": params.get("sni", host) or host,
            "insecure": params.get("allowinsecure") == "1" or params.get("insecure") == "1",
            "utls": {"enabled": True, "fingerprint": _echo_nn(params.get("fp"), "chrome") or "chrome"},
        }
        if params.get("alpn"):
            out["tls"]["alpn"] = [a.strip() for a in params["alpn"].split(",") if a.strip()]

    if net == "ws":
        out["transport"] = {
            "type": "ws",
            "path": _echo_nn(params.get("path"), "/"),
            "headers": {"Host": params.get("host", host)},
        }
    elif net == "grpc":
        out["transport"] = {"type": "grpc", "service_name": _echo_nn(params.get("servicename"), "")}
    elif net == "httpupgrade":
        out["transport"] = {
            "type": "httpupgrade",
            "path": _echo_nn(params.get("path"), "/"),
            "host": params.get("host", host),
        }

    if mux_cfg.get("enabled"):
        out["multiplex"] = {
            "enabled": True,
            "protocol": "h2mux",
            "max_connections": int(_echo_nn(mux_cfg.get("concurrency"), 8)),
            "min_streams": 4,
        }
    return out


AI_SRS_FILES = [
    ("geosite-ai-cat", "geosite-category-ai-!cn.srs"),
    ("geosite-gemini", "geosite-google-gemini.srs"),
    ("geosite-deepmind", "geosite-google-deepmind.srs"),
    ("geosite-openai", "geosite-openai.srs"),
    ("geosite-anthropic", "geosite-anthropic.srs"),
    ("geosite-perplexity", "geosite-perplexity.srs"),
    ("geosite-xai", "geosite-xai.srs"),
    ("geosite-binance", "geosite-binance.srs"),
    ("geosite-okx", "geosite-okx.srs"),
    ("geosite-bybit", "geosite-bybit.srs"),
]

AI_EXTRA_SUFFIXES = [
    "gemini.google.com", "bard.google.com", "aistudio.google.com", "makersuite.google.com",
    "generativelanguage.googleapis.com", "ai.google.dev", "deepmind.google", "deepmind.com",
    "alkalimakersuite-pa.clients6.google.com", "robinfrontend-pa.clients6.google.com",
    "proactivebackend-pa.clients6.google.com", "waa-pa.clients6.google.com",
    "geller-pa.googleapis.com", "clients6.google.com", "ogs.google.com",
    "openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com",
    "anthropic.com", "claude.ai", "perplexity.ai", "x.ai", "grok.com",
    "copilot.microsoft.com", "cursor.com", "cursor.sh",
    "binance.com", "bybit.com", "okx.com",
]

def build_singbox_config(
    profile: dict,
    mode: str,
    dns_server: str,
    mtu: int,
    iran_split: bool,
    adblock: bool,
    mux_cfg: dict,
    split_mode: str,
    split_apps: list[str],
    socks_port: int = 10808,
    tun_stack: str = "gvisor",
    app_dir: str | None = None,
    ai_profile: dict | None = None,
    local_dns: str = "8.8.8.8",
) -> dict:
    if not isinstance(profile, dict): raise ValueError("Invalid server profile")
    profile = {_k: _v for _k, _v in profile.items() if _v is not None}
    profile.setdefault("rawConfig", "")
    profile.setdefault("name", "Server")
    profile.setdefault("protocol", "")
    profile.setdefault("host", "")
    profile.setdefault("port", 443)
    if not str(profile.get("rawConfig") or "").strip(): raise ValueError("Missing server rawConfig")
    mux_cfg = mux_cfg if isinstance(mux_cfg, dict) else {}
    split_apps = [x for x in (split_apps if isinstance(split_apps, (list, tuple, set)) else []) if x]
    if isinstance(ai_profile, dict):
        ai_profile = {_k: _v for _k, _v in ai_profile.items() if _v is not None}
        if not str(ai_profile.get("rawConfig") or "").strip(): ai_profile = None
    else:
        ai_profile = None
    mode = str(mode or 'tun')
    dns_server = str(dns_server or '1.1.1.1')
    split_mode = str(split_mode or 'exclude')
    mtu = int(mtu or 1400)
    proxy_out = build_outbound(profile, mtu, mux_cfg)
    dns_remote = (dns_server or "").strip()
    if not dns_remote or "adguard-dns.com" in dns_remote.lower() or dns_remote in ("94.140.14.14", "94.140.15.15"):
        dns_remote = "tcp://1.1.1.1"

    remote_dns_entry = {
        "tag": "remote",
        "address": dns_remote,
        "detour": "proxy",
    }
    parsed_dns_host = urlparse(dns_remote).hostname if "://" in dns_remote else dns_remote.split("/")[0].split(":")[0]
    if parsed_dns_host and not IPV4_RE.match(parsed_dns_host) and ":" not in parsed_dns_host:
        remote_dns_entry["address_resolver"] = "local"

    base_dir = Path(app_dir) if app_dir else Path(".")
    geoip_ir = base_dir / "geoip-ir.srs"
    geosite_ir = base_dir / "geosite-ir.srs"
    rule_sets = []
    if iran_split and geoip_ir.exists() and geoip_ir.stat().st_size > 100:
        rule_sets.append({"tag": "geoip-ir", "type": "local", "format": "binary", "path": str(geoip_ir)})
    if iran_split and geosite_ir.exists() and geosite_ir.stat().st_size > 100:
        rule_sets.append({"tag": "geosite-ir", "type": "local", "format": "binary", "path": str(geosite_ir)})
    rs_tags = [r["tag"] for r in rule_sets]
    ai_out = None
    ai_rs_tags = []
    if ai_profile and ai_profile.get("id") != profile.get("id"):
        try:
            ai_out = build_outbound(ai_profile, mtu, {})
            ai_out["tag"] = "ai-proxy"
            for tag_name, fname in AI_SRS_FILES:
                fpath = base_dir / fname
                if fpath.exists() and fpath.stat().st_size > 100:
                    rule_sets.append({"tag": tag_name, "type": "local", "format": "binary", "path": str(fpath)})
                    ai_rs_tags.append(tag_name)
        except Exception:
            ai_out = None

    dns_rules = [{"outbound": "any", "server": "local"}]
    if ai_out:
        if ai_rs_tags:
            dns_rules.append({"rule_set": ai_rs_tags, "server": "ai-dns"})
        dns_rules.append({"domain_suffix": AI_EXTRA_SUFFIXES, "server": "ai-dns"})
    if iran_split:
        dns_rules.append({"domain_suffix": IRAN_EXTRA_SUFFIXES, "server": "local"})
        if "geosite-ir" in rs_tags:
            dns_rules.append({"rule_set": ["geosite-ir"], "server": "local"})
    if adblock:
        dns_rules.append({"domain_suffix": AD_DOMAIN_SUFFIXES, "server": "block"})

    inbounds = [
        {
            "type": "mixed",
            "tag": "mixed-in",
            "listen": "127.0.0.1",
            "listen_port": socks_port,
            "sniff": True,
        }
    ]

    if mode == "tun":
        tun_inb = {
            "type": "tun",
            "tag": "tun-in",
            "address": ["172.19.0.1/30"],
            "mtu": max(1200, min(1500, int(mtu))),
            "auto_route": True,
            "strict_route": False,
            "endpoint_independent_nat": True,
            "stack": tun_stack,
            "sniff": True,
            "route_exclude_address": ["1.0.0.1/32"],
        }
        if sys.platform != "darwin":
            tun_inb["interface_name"] = "EcholicenseTUN"
        inbounds.append(tun_inb)

    route_rules = [
        {"protocol": "dns", "outbound": "dns-out"},
        {"port": 53, "outbound": "dns-out"},
        {"ip_cidr": ["10.10.34.34/32", "10.10.34.35/32", "10.10.34.36/32"], "outbound": "block"},
        {"ip_is_private": True, "outbound": "direct"},
        {"ip_cidr": ["1.1.1.1/32"], "outbound": "proxy"},
    ]
    if ai_out:
        if ai_rs_tags:
            route_rules.append({"network": "udp", "port": 443, "rule_set": ai_rs_tags, "outbound": "block"})
            route_rules.append({"rule_set": ai_rs_tags, "outbound": "ai-proxy"})
        route_rules.append({"network": "udp", "port": 443, "domain_suffix": AI_EXTRA_SUFFIXES, "outbound": "block"})
        route_rules.append({"domain_suffix": AI_EXTRA_SUFFIXES, "outbound": "ai-proxy"})

    if adblock:
        route_rules.append({"domain_suffix": AD_DOMAIN_SUFFIXES, "outbound": "block"})

    if iran_split:
        route_rules.append({"domain_suffix": IRAN_EXTRA_SUFFIXES, "outbound": "direct"})
        if rs_tags:
            route_rules.append({"rule_set": rs_tags, "outbound": "direct"})

    clean_apps = [a.strip() for a in (split_apps or []) if a.strip()]
    final_outbound = "proxy"

    if clean_apps:
        if split_mode == "only":
            route_rules.append({"process_name": clean_apps, "outbound": "proxy"})
            final_outbound = "direct"
        else:
            route_rules.append({"process_name": clean_apps, "outbound": "direct"})

    route_obj = {
        "auto_detect_interface": True,
        "rules": route_rules,
        "final": final_outbound,
    }
    if rule_sets:
        route_obj["rule_set"] = rule_sets

    cfg = {
        "log": {"level": "warn", "timestamp": True},
        "dns": {
            "servers": [
                remote_dns_entry,
                {"tag": "local", "address": (local_dns if IPV4_RE.match(local_dns or "") else "8.8.8.8"), "detour": "direct"},
                {"tag": "block", "address": "rcode://success"},
            ],
            "rules": dns_rules,
            "strategy": "ipv4_only",
        },
        "inbounds": inbounds,
        "outbounds": [
            proxy_out,
            {"type": "direct", "tag": "direct"},
            {"type": "block", "tag": "block"},
            {"type": "dns", "tag": "dns-out"},
        ],
        "route": route_obj,
    }
    if ai_out:
        cfg.setdefault("dns", {}).setdefault("servers", []).append(
            {"tag": "ai-dns", "address": "1.1.1.1", "detour": "ai-proxy"}
        )
        cfg.setdefault("outbounds", []).append(ai_out)
    return cfg
