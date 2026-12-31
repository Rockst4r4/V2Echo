import atexit
import base64
import hashlib
import ipaddress
import json
import urllib.request
import ssl
import os
import platform
import re
import ctypes
import socket
import struct
import subprocess
import sys

# --- Null-Safe & Windowed Stdio Runtime Guards ---
import io as _echo_io
import traceback as _echo_tb

def _echo_nn(val, default):
    return default if val is None else val

if getattr(sys, "stdin", None) is None:
    sys.stdin = _echo_io.StringIO()
if getattr(sys, "stdout", None) is None:
    sys.stdout = _echo_io.StringIO()
if getattr(sys, "stderr", None) is None:
    sys.stderr = _echo_io.StringIO()

def _echo_extract_vmess_host(uri: str) -> str:
    s = str(uri or "").strip()
    if not s.lower().startswith("vmess://"):
        return ""
    try:
        b64 = s[8:].split("#", 1)[0].strip()
        b64 += "=" * ((4 - len(b64) % 4) % 4)
        raw = base64.urlsafe_b64decode(b64.encode()).decode("utf-8", "ignore")
        j = json.loads(raw)
        if isinstance(j, dict):
            return str(j.get("add") or "").strip()
    except Exception:
        pass
    return ""
# -------------------------------------------------

import threading

# --- Thread-Safe Process & Connection Lock Guards ---
import traceback as _echo_tb_mod

_ECHO_LOCK_INIT = threading.Lock()

def _echo_op_lock(obj):
    lk = getattr(obj, "_echo_op_rlock", None)
    if lk is None:
        with _ECHO_LOCK_INIT:
            lk = getattr(obj, "_echo_op_rlock", None)
            if lk is None:
                lk = threading.RLock()
                setattr(obj, "_echo_op_rlock", lk)
    return lk

def _echo_proc_alive(p) -> bool:
    try:
        return p is not None and p.poll() is None
    except Exception:
        return False

def _echo_proc_exited(p) -> bool:
    try:
        return p is not None and p.poll() is not None
    except Exception:
        return False
# ----------------------------------------------------

import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import psutil
import requests
import webview

try:
    import pystray
    from PIL import Image, ImageDraw
except ImportError:
    pystray = None
    Image = None
    ImageDraw = None

from singbox_config import build_singbox_config

IS_MACOS = sys.platform == "darwin"

WIN_TIMEZONE_MAP = [
    (r"🇺🇸|united states|\busa?\b|america|آمریکا|امریکا|aws|amazon|ashburn|new york|ai[\s\-_]*pro", "Eastern Standard Time"),
    (r"🇩🇪|germany|frankfurt|آلمان|\bde\b", "W. Europe Standard Time"),
    (r"🇳🇱|netherlands|amsterdam|هلند|\bnl\b", "W. Europe Standard Time"),
    (r"🇫🇮|finland|helsinki|فنلاند|\bfi\b", "FLE Standard Time"),
    (r"🇬🇧|united kingdom|london|انگلیس|\buk\b|\bgb\b", "GMT Standard Time"),
    (r"🇫🇷|france|paris|فرانسه|\bfr\b", "Romance Standard Time"),
    (r"🇹🇷|turkey|istanbul|ترکیه|\btr\b", "Turkey Standard Time"),
    (r"🇦🇪|uae|dubai|امارات|دبی|\bae\b", "Arabian Standard Time"),
    (r"🇨🇦|canada|toronto|کانادا|\bca\b", "Eastern Standard Time"),
    (r"🇸🇬|singapore|سنگاپور|\bsg\b", "Singapore Standard Time"),
]

try:
    import macos_support
except Exception:
    macos_support = None

try:
    import winreg
except ImportError:
    winreg = None

APP_NAME = "EcholicenseVPN"
AI_ROUTING_DOMAINS = [
    "openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com",
    "anthropic.com", "claude.ai", "gemini.google.com", "generativelanguage.googleapis.com",
    "aistudio.google.com", "perplexity.ai", "x.ai", "grok.com",
    "binance.com", "bybit.com", "okx.com",
]

APP_VERSION = "2.1.7"
BUILD_EPOCH = 0
ANNOUNCEMENT_URL = "https://raw.githubusercontent.com/Rockst4r4/V2Echo/main/announcements.json"
SOCKS_PORT = 10808
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
PROXY_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
KILLSWITCH_PREFIX = "EcholicenseKillSwitch"
WG_TUNNEL_NAME = "EcholicenseWG"
ANSI_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "").strip()


def find_free_port(preferred: int = 10808) -> int:
    for port in [preferred] + list(range(10809, 10890)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


# ================= Portable Edition Runtime Engine =================
import atexit as _atexit
import shutil as _shutil
import tempfile as _tempfile

PORTABLE_BUILD = False
_PORTABLE_CACHE: dict[str, object] = {}
_ACTIVE_CONTROLLER_REF = None


def _get_outer_exe_path() -> Path:
    exe = Path(sys.executable).resolve()
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            if exe.parent == Path(meipass).resolve() and getattr(sys, "orig_argv", None):
                cand = Path(sys.orig_argv[0]).resolve()
                if cand.exists():
                    return cand
        except Exception:
            pass
    return exe


def _is_ephemeral_archive_dir(folder: Path) -> bool:
    try:
        tmp_root = Path(_tempfile.gettempdir()).resolve()
        f_res = folder.resolve()
        if tmp_root == f_res or tmp_root in f_res.parents:
            rel_parts = f_res.relative_to(tmp_root).parts
            for part in rel_parts:
                if re.match(r"^(rar\$|7z|temp\d+_|wz[0-9a-f]+|bnz\.|_mei)|.*\.zip$", part, re.I):
                    return True
            return True
    except Exception:
        pass
    return False


def is_portable_mode() -> bool:
    if os.name != "nt":
        return False
    if "flag" in _PORTABLE_CACHE:
        return bool(_PORTABLE_CACHE["flag"])
    res = bool(PORTABLE_BUILD) or (os.environ.get("ECHOLICENSE_PORTABLE") == "1")
    if not res and getattr(sys, "frozen", False):
        exe_path = _get_outer_exe_path()
        exe_dir = exe_path.parent
        if "portable" in exe_path.stem.lower():
            res = True
        elif any((exe_dir / rel).exists() for rel in ("portable.flag", "data/portable.flag", "EcholicenseVPN_Data/portable.flag")):
            res = True
    _PORTABLE_CACHE["flag"] = res
    return res


def get_portable_data_dir() -> Path:
    if "data_dir" in _PORTABLE_CACHE:
        return _PORTABLE_CACHE["data_dir"]  # type: ignore[return-value]
    base_dir = _get_outer_exe_path().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    fallback = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "EcholicenseVPN-Portable"

    if _is_ephemeral_archive_dir(base_dir):
        fallback.mkdir(parents=True, exist_ok=True)
        _PORTABLE_CACHE["data_dir"] = fallback
        return fallback

    if (base_dir / "data").is_dir() or "echolicense" in base_dir.name.lower():
        cand = base_dir / "data"
    else:
        cand = base_dir / "EcholicenseVPN_Data"

    try:
        cand.mkdir(parents=True, exist_ok=True)
        probe = cand / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        _PORTABLE_CACHE["data_dir"] = cand
        return cand
    except Exception:
        fallback.mkdir(parents=True, exist_ok=True)
        _PORTABLE_CACHE["data_dir"] = fallback
        return fallback


def _terminate_orphan_core_procs(core_dir: Path) -> None:
    try:
        core_norm = str(core_dir.resolve()).lower()
        for proc in psutil.process_iter(["name", "exe"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                pexe = (proc.info.get("exe") or "").lower()
                if pname in ("sing-box.exe", "wireguard.exe") and pexe.startswith(core_norm):
                    proc.terminate()
                    proc.wait(timeout=2)
            except Exception:
                continue
    except Exception:
        pass


def ensure_portable_core_dir() -> Path:
    if "core_dir" in _PORTABLE_CACHE:
        return _PORTABLE_CACHE["core_dir"]  # type: ignore[return-value]

    outer_dir = _get_outer_exe_path().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    if (not _is_ephemeral_archive_dir(outer_dir)) and (outer_dir / "sing-box.exe").exists() and (outer_dir / "wintun.dll").exists():
        _PORTABLE_CACHE["core_dir"] = outer_dir
        return outer_dir

    meipass = Path(getattr(sys, "_MEIPASS", str(outer_dir)))
    payload_dir = meipass / "portable_payload"
    if not payload_dir.is_dir():
        _PORTABLE_CACHE["core_dir"] = outer_dir
        return outer_dir

    core_dir = get_portable_data_dir() / "core"
    core_dir.mkdir(parents=True, exist_ok=True)
    stamp_file = core_dir / ".build_stamp"
    expected_stamp = str(_echo_nn(globals().get("BUILD_EPOCH"), 0))

    if (
        stamp_file.exists()
        and stamp_file.read_text(encoding="utf-8", errors="ignore").strip() == expected_stamp
        and (core_dir / "sing-box.exe").exists()
        and (core_dir / "wintun.dll").exists()
    ):
        _PORTABLE_CACHE["core_dir"] = core_dir
        return core_dir

    killed_once = False
    for src in payload_dir.iterdir():
        if not src.is_file():
            continue
        dst = core_dir / src.name
        if dst.exists() and dst.stat().st_size == src.stat().st_size and expected_stamp != "0":
            try:
                if stamp_file.exists() and stamp_file.read_text(encoding="utf-8", errors="ignore").strip() == expected_stamp:
                    continue
            except Exception:
                pass
        tmp = core_dir / f"{src.name}.tmp"
        _shutil.copy2(src, tmp)
        try:
            os.replace(tmp, dst)
        except PermissionError:
            if not killed_once:
                _terminate_orphan_core_procs(core_dir)
                killed_once = True
                time.sleep(0.25)
            try:
                os.replace(tmp, dst)
            except Exception:
                tmp.unlink(missing_ok=True)

    try:
        stamp_file.write_text(expected_stamp, encoding="utf-8")
    except Exception:
        pass
    _PORTABLE_CACHE["core_dir"] = core_dir
    return core_dir


def _apply_portable_startup_registry(enabled: bool) -> None:
    if os.name != "nt" or not winreg:
        return
    reg_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    val_name = "EcholicenseVPN_Portable"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled and getattr(sys, "frozen", False):
                winreg.SetValueEx(key, val_name, 0, winreg.REG_SZ, f'"{_get_outer_exe_path()}"')
            else:
                try:
                    winreg.DeleteValue(key, val_name)
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def _cleanup_portable_host_traces() -> None:
    if not is_portable_mode():
        return
    ctrl = globals().get("_ACTIVE_CONTROLLER_REF")
    if ctrl is not None:
        try:
            if ctrl._state.get("connectionState") != "DISCONNECTED":
                ctrl.disconnect(keep_killswitch=False)
        except Exception:
            pass
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    for rule_name in ("EcholicenseSingBoxPortable", "EcholicenseAppPortable"):
        try:
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule_name}"],
                capture_output=True, creationflags=flags, timeout=3
            )
        except Exception:
            pass


def install_portable_self_update(new_exe_path: Path) -> bool:
    if not is_portable_mode() or not getattr(sys, "frozen", False):
        return False
    target_exe = _get_outer_exe_path()
    if not new_exe_path.exists() or new_exe_path.stat().st_size < 4 * 1024 * 1024:
        return False
    ctrl = globals().get("_ACTIVE_CONTROLLER_REF")
    if ctrl is not None:
        try:
            ctrl.disconnect(keep_killswitch=False)
        except Exception:
            pass
    pid = os.getpid()
    bat_path = Path(_tempfile.gettempdir()) / f"echo_portable_upd_{pid}.cmd"
    bat_lines = [
        "@echo off",
        "chcp 65001 >nul",
        "for /L %%i in (1,1,20) do (",
        f'  tasklist /FI "PID eq {pid}" 2>NUL | find /I "{pid}" >NUL',
        "  if errorlevel 1 goto :do_copy",
        "  ping 127.0.0.1 -n 2 >nul",
        ")",
        ":do_copy",
        f'move /Y "{new_exe_path}" "{target_exe}" >nul 2>&1',
        f'if exist "{new_exe_path}" copy /Y "{new_exe_path}" "{target_exe}" >nul 2>&1',
        f'del /F /Q "{new_exe_path}" >nul 2>&1',
        f'start "" "{target_exe}"',
        'del /F /Q "%~f0" >nul 2>&1',
        "",
    ]
    bat_path.write_text("\r\n".join(bat_lines), encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd.exe", "/c", str(bat_path)], creationflags=flags, close_fds=True)
    os._exit(0)


def _configure_portable_environment() -> None:
    if not is_portable_mode():
        return
    try:
        d = get_portable_data_dir()
        wv = d / "webview"
        if str(wv).startswith(os.sep * 2):
            wv = Path(os.environ.get("LOCALAPPDATA") or _tempfile.gettempdir()) / "EcholicenseVPN-Portable" / "webview"
        wv.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("WEBVIEW2_USER_DATA_FOLDER", str(wv))
    except Exception:
        pass


_configure_portable_environment()
_atexit.register(_cleanup_portable_host_traces)
# ===================================================================

def _orig_get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent

def get_app_dir() -> Path:
    if is_portable_mode():
        return ensure_portable_core_dir()
    return _orig_get_app_dir()


def get_resource_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def get_data_dir() -> Path:
    if IS_MACOS:
        base = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_hwid() -> str:
    raw = f"{platform.node()}-{uuid.getnode()}-{platform.machine()}"
    if IS_MACOS and macos_support:
        mac_uuid = macos_support.get_macos_hardware_uuid()
        if mac_uuid:
            raw = f"echo_mac_{mac_uuid}"
    elif winreg:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                guid, _ = winreg.QueryValueEx(key, "MachineGuid")
                if guid:
                    raw = f"echo_pc_{guid}"
        except Exception:
            pass
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def get_device_headers() -> dict:
    if IS_MACOS:
        ver_os = platform.mac_ver()[0] or platform.release()
        dev_os = "macOS"
        dev_model = f"Mac {platform.machine()}"
    else:
        ver_os = platform.release()
        dev_os = "Windows"
        dev_model = f"PC {platform.machine()}"
    return {
        "User-Agent": "v2rayNG/1.9.15",
        "Accept": "*/*",
        "x-hwid": get_hwid(),
        "x-device-os": dev_os,
        "x-ver-os": ver_os,
        "x-device-model": dev_model,
    }


def is_ai_pro(name: str) -> bool:
    low = name.lower()
    if any(k in low for k in ("ai pro", "aipro", "ai-pro", "ai_pro")):
        return True
    return bool(re.search(r"(^|[\s\-_\[\]()|])ai([\s\-_\[\]()|]|$)", low))


def is_gaming(name: str, proto: str) -> bool:
    low = name.lower()
    has_word = any(k in low for k in ("gaming", "game", "گیم"))
    return proto.upper() == "WIREGUARD" and has_word


def parse_endpoint(endpoint: str) -> tuple[str, int]:
    ep = endpoint.strip()
    if ep.startswith("[") and "]:" in ep:
        h, p = ep[1:].split("]:", 1)
        return h, int(p) if p.isdigit() else 51820
    if ":" in ep:
        h, p = ep.rsplit(":", 1)
        return h.strip(), int(p.strip()) if p.strip().isdigit() else 51820
    return ep or "wireguard", 51820


def parse_wireguard_uri(line: str) -> dict | None:
    try:
        base, frag = (line.split("#", 1) + [""])[:2]
        rest = base.split("://", 1)[1]
        if "@" not in rest:
            return None
        priv_raw, after_at = rest.split("@", 1)
        priv = unquote(priv_raw).strip()
        host_part, query_raw = (after_at.split("?", 1) + [""])[:2]
        host, port = parse_endpoint(host_part.rstrip("/"))
        params = {k.lower(): unquote(v[0]) for k, v in parse_qs(query_raw).items() if v}
        pub = _echo_nn(params.get("publickey"), "").strip()
        if not pub:
            return None
        addr = _echo_nn(params.get("address"), "10.0.0.2/32")
        psk = _echo_nn(params.get("presharedkey"), "").strip()
        reserved = _echo_nn(params.get("reserved"), "").strip()
        ep_fmt = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        lines = [
            "[Interface]",
            f"PrivateKey = {priv}",
            f"Address = {addr}",
            "MTU = 1280",
        ]
        if reserved:
            lines.append(f"Reserved = {reserved}")
        lines += [
            "",
            "[Peer]",
            f"PublicKey = {pub}",
            f"Endpoint = {ep_fmt}",
            "AllowedIPs = 0.0.0.0/0, ::/0",
            "PersistentKeepalive = 25",
        ]
        if psk:
            lines.append(f"PresharedKey = {psk}")
        name = unquote(frag).strip() or f"WireGuard ({host})"
        return {
            "id": str(uuid.uuid4()),
            "name": name,
            "protocol": "WIREGUARD",
            "rawConfig": "\n".join(lines),
            "host": host,
            "port": port,
            "pingMs": -1,
            "isAiPro": is_ai_pro(name),
            "isGaming": is_gaming(name, "WIREGUARD"),
        }
    except Exception:
        return None


def _b64_decode_text(raw: str) -> str:
    s = unquote(raw.strip()).replace("-", "+").replace("_", "/")
    s = "".join(s.split())
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.b64decode(s + pad).decode("utf-8")


def parse_shadowsocks_uri(line: str) -> dict | None:
    try:
        base, frag = (line.split("#", 1) + [""])[:2]
        body = base.split("://", 1)[1].strip()
        if "?" in body:
            body, _query = body.split("?", 1)
        body = body.rstrip("/")

        if "@" in body:
            userinfo, host_port = body.rsplit("@", 1)
            ui_unquoted = unquote(userinfo)
            if ":" in ui_unquoted:
                creds = ui_unquoted
            else:
                creds = _b64_decode_text(userinfo)
        else:
            decoded = _b64_decode_text(body)
            if "@" not in decoded:
                return None
            creds, host_port = decoded.rsplit("@", 1)

        if ":" not in creds:
            return None
        method, password = creds.split(":", 1)
        if not method.strip():
            return None

        host_port = host_port.rstrip("/")
        host, port = parse_endpoint(host_port)
        if not host:
            return None

        name = unquote(frag).strip() or f"Shadowsocks ({host})"
        return {
            "id": str(uuid.uuid4()),
            "name": name,
            "protocol": "SHADOWSOCKS",
            "rawConfig": line,
            "host": host,
            "port": port or 8388,
            "pingMs": -1,
            "isAiPro": is_ai_pro(name),
            "isGaming": is_gaming(name, "SHADOWSOCKS"),
        }
    except Exception:
        return None


def parse_servers(raw_text: str) -> list[dict]:
    text = raw_text.strip()
    if "[interface]" in text.lower() and "[peer]" in text.lower():
        ep_val = ""
        for ln in text.splitlines():
            clean = ln.split("#", 1)[0].split(";", 1)[0].strip()
            if clean.lower().startswith("endpoint") and "=" in clean:
                ep_val = clean.split("=", 1)[1].strip()
                break
        host, port = parse_endpoint(ep_val)
        name = f"Gaming WireGuard ({host})"
        return [{
            "id": str(uuid.uuid4()),
            "name": name,
            "protocol": "WIREGUARD",
            "rawConfig": text,
            "host": host,
            "port": port,
            "pingMs": -1,
            "isAiPro": False,
            "isGaming": True,
        }]

    if "://" not in text:
        try:
            pad = "=" * ((4 - len(text.replace("\n", "")) % 4) % 4)
            text = base64.b64decode(text.replace("\n", "") + pad).decode("utf-8", errors="ignore")
        except Exception:
            pass

    out = []
    for line in [l.strip() for l in text.splitlines() if l.strip()]:
        low = line.lower()
        if low.startswith("wireguard://"):
            item = parse_wireguard_uri(line)
            if item:
                out.append(item)
        elif low.startswith("ss://"):
            item = parse_shadowsocks_uri(line)
            if item:
                out.append(item)
        elif low.startswith(("vless://", "trojan://")):
            proto = "VLESS" if low.startswith("vless://") else "TROJAN"
            try:
                base, frag = (line.split("#", 1) + [""])[:2]
                u = urlparse(base.replace(" ", "%20"))
                if not u.hostname:
                    continue
                name = unquote(frag).strip() or f"{proto} Server"
                out.append({
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "protocol": proto,
                    "rawConfig": line,
                    "host": u.hostname,
                    "port": u.port or 443,
                    "pingMs": -1,
                    "isAiPro": is_ai_pro(name),
                    "isGaming": is_gaming(name, proto),
                })
            except Exception:
                continue
        elif low.startswith("vmess://"):
            try:
                b64 = line.split("://", 1)[1].strip()
                pad = "=" * ((4 - len(b64) % 4) % 4)
                obj = json.loads(base64.b64decode(b64 + pad).decode("utf-8"))
                name = str(obj.get("ps") or "VMess Server")
                out.append({
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "protocol": "VMESS",
                    "rawConfig": line,
                    "host": str(_echo_nn(obj.get("add"), "")),
                    "port": int(_echo_nn(obj.get("port"), 443)),
                    "pingMs": -1,
                    "isAiPro": is_ai_pro(name),
                    "isGaming": is_gaming(name, "VMESS"),
                })
            except Exception:
                continue
    return out


def parse_userinfo(header: str) -> dict:
    info = {"upload": 0, "download": 0, "total": 0, "expire": 0, "hasInfo": False}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = [x.strip() for x in part.split("=", 1)]
            try:
                num = int(float(v))
            except ValueError:
                num = 0
            kl = k.lower()
            if kl in ("upload", "download", "total", "expire"):
                info[kl] = num
                info["hasInfo"] = True
    return info


class EcholicenseApi:
    def __init__(self):
        global _ACTIVE_CONTROLLER_REF
        _ACTIVE_CONTROLLER_REF = self
        if is_portable_mode():
            self._data_dir = get_portable_data_dir()
            self._data_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._data_dir = get_data_dir()
        self._state_file = self._data_dir / "state.json"
        self._log_file = self._data_dir / "core.log"
        self._proc: subprocess.Popen | None = None
        self._native_wg_active = False
        self._log_fh = None
        self._active_port = SOCKS_PORT
        self._phys_if_index = None
        self._phys_ip = None
        self._capture_physical_interface()
        self._connected_at = 0.0
        self._last_net = psutil.net_io_counters()
        self._last_net_ts = time.time()
        self._window = None
        self._tray = None
        self._quitting = False
        self._last_tray_sig = None
        self._phys_gw = None
        self._direct_route_active = False
        self._ping_lock = threading.Lock()
        self._update_lock = threading.Lock()
        self._update_state = {
            "available": False,
            "latestTag": "",
            "downloadUrl": "",
            "fileName": "",
            "sizeMb": 0.0,
            "checking": False,
            "downloading": False,
            "progress": 0,
            "statusFa": "",
            "statusEn": "",
        }
        self._direct_hist: list[int] = []
        self._vpn_hist: list[int] = []
        self._direct_attempts: list[bool] = []
        self._vpn_attempts: list[bool] = []
        self._live_ping = {
            "directMs": -1,
            "directJitter": -1,
            "directHistory": [],
            "vpnMs": -1,
            "vpnJitter": -1,
            "vpnHistory": [],
            "deltaMs": None,
            "deltaJitter": None,
            "qualityScore": 0,
            "qualityLevel": "offline",
            "qualityFa": "در حال سنجش پینگ 1.1.1.1...",
            "qualityEn": "Probing 1.1.1.1...",
            "packetLossPct": 0,
            "congestionMs": 0,
        }

        self._state = self._load_saved_state()
        self._vpn_hist = []
        self._vpn_attempts = []
        self._failover_streak = 0
        self._last_failover_ts = 0.0
        self._ensure_deeplink_protocol()
        self._state["connectionState"] = "DISCONNECTED"
        self._state["statusMessage"] = "Ready to connect"
        self._state["version"] = APP_VERSION
        self._state["hwid"] = get_hwid()

        atexit.register(self._cleanup_on_exit)
        threading.Thread(target=self._background_loops, daemon=True).start()
        threading.Thread(target=self._live_ping_loop, daemon=True).start()

    def _default_state(self) -> dict:
        return {
            "language": "en",
            "mode": "proxy" if IS_MACOS else "tun",
            "autoTzSync": False,
            "connectionState": "DISCONNECTED",
            "statusMessage": "Ready to connect",
            "subscriptions": [],
            "activeSubId": None,
            "servers": [],
            "activeServerId": None,
            "subInfo": {"upload": 0, "download": 0, "total": 0, "expire": 0, "hasInfo": False},
            "aiProOnly": False,
            "gamingOnly": False,
            "killSwitch": False,
            "startupApp": False,
            "autoConnect": False,
            "smartFailover": True,
            "smartAiRouting": False,
            "lastTrafficAlertDate": "",
            "iranSplit": True,
            "adBlocker": True,
            "autoMtu": True,
            "mtu": 1360,
            "manualDns": "",
            "activeDns": "Auto Failover",
            "mux": {"enabled": False, "concurrency": 8, "xudp": 16},
            "splitMode": "bypass",
            "splitApps": [],
            "announcement": None,
            "dismissedAnnouncementId": 0,
            "lastNotifiedId": 0,
            "lastNotifiedUpdateKey": "",
            "botUsername": "echopress_bot",
        }

    def _load_saved_state(self) -> dict:
        st = self._default_state()
        if is_portable_mode():
            st["startupApp"] = False
        if self._state_file.exists():
            try:
                saved = json.loads(self._state_file.read_text(encoding="utf-8"))
                st.update(saved)
            except Exception:
                pass
        if not isinstance(st.get("mux"), dict): st["mux"] = {}
        if not isinstance(st.get("splitApps"), list): st["splitApps"] = []
        if not isinstance(st.get("servers"), list): st["servers"] = []
        else: st["servers"] = [s for s in st["servers"] if isinstance(s, dict)]
        st["isPortable"] = is_portable_mode()
        return st

    def _save_state(self):
        persist_keys = [
            "language", "mode", "subscriptions", "activeSubId", "servers", "activeServerId",
            "subInfo", "aiProOnly", "gamingOnly", "killSwitch", "startupApp", "autoConnect",
            "iranSplit", "adBlocker", "autoMtu", "mtu", "manualDns", "mux",
            "splitMode", "splitApps", "dismissedAnnouncementId", "lastNotifiedId", "botUsername", "smartFailover", "smartAiRouting", "lastTrafficAlertDate",
        ]
        payload = {k: self._state.get(k) for k in persist_keys}
        try:
            self._state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _run_hidden(self, args: list[str]) -> int:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            r = subprocess.run(args, capture_output=True, text=True, creationflags=flags, timeout=5)
            return r.returncode
        except Exception:
            return 1

    def _set_windows_proxy(self, enabled: bool):
        if IS_MACOS and macos_support:
            if enabled:
                macos_support.set_system_proxy("127.0.0.1", self._active_port)
            else:
                macos_support.clear_system_proxy()
            return
        if not winreg:
            return
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PROXY_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1 if enabled else 0)
                if enabled:
                    winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, f"127.0.0.1:{self._active_port}")
                    winreg.SetValueEx(key, "ProxyOverride", 0, winreg.REG_SZ, "localhost;127.*;10.*;192.168.*;*.ir;<local>")
        except Exception:
            pass

    def _apply_startup_registry(self, enabled: bool):
        if is_portable_mode():
            _apply_portable_startup_registry(bool(enabled))
            return
        if IS_MACOS and macos_support:
            exe = sys.executable if getattr(sys, "frozen", False) else None
            macos_support.set_autostart(bool(enabled), exe)
            return
        if not winreg:
            return
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    exe = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{Path(__file__).resolve()}"'
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, exe)
                else:
                    try:
                        winreg.DeleteValue(key, APP_NAME)
                    except FileNotFoundError:
                        pass
        except Exception:
            pass

    def _clear_killswitch_rules(self):
        if IS_MACOS and macos_support:
            macos_support.disable_killswitch()
            return
        if os.name != "nt":
            return
        for suffix in ("AllowLoopback", "AllowServer", "AllowLan", "AllowCore", "BlockLeak"):
            self._run_hidden(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={KILLSWITCH_PREFIX}_{suffix}"])

    def _apply_killswitch_rules(self, server_host: str):
        if IS_MACOS and macos_support:
            try:
                srv_ip = socket.gethostbyname(server_host)
            except Exception:
                srv_ip = ""
            macos_support.enable_killswitch(srv_ip)
            return
        if os.name != "nt":
            return
        self._clear_killswitch_rules()
        try:
            server_ip = socket.gethostbyname(server_host)
        except Exception:
            server_ip = ""
        self._run_hidden(["netsh", "advfirewall", "firewall", "add", "rule", f"name={KILLSWITCH_PREFIX}_AllowLoopback", "dir=out", "action=allow", "remoteip=127.0.0.0/8"])
        self._run_hidden(["netsh", "advfirewall", "firewall", "add", "rule", f"name={KILLSWITCH_PREFIX}_AllowLan", "dir=out", "action=allow", "remoteip=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"])
        if server_ip:
            self._run_hidden(["netsh", "advfirewall", "firewall", "add", "rule", f"name={KILLSWITCH_PREFIX}_AllowServer", "dir=out", "action=allow", f"remoteip={server_ip}"])
        singbox_exe = str(get_app_dir() / "sing-box.exe")
        if os.path.exists(singbox_exe):
            self._run_hidden(["netsh", "advfirewall", "firewall", "add", "rule", f"name={KILLSWITCH_PREFIX}_AllowCore", "dir=out", "action=allow", f"program={singbox_exe}"])


    def _build_native_wg_conf(self, raw_conf: str, dns_ip: str, mtu: int) -> str | None:
        section = ""
        priv_key, pub_key, psk, endpoint, addrs = "", "", "", "", []
        for raw_ln in raw_conf.splitlines():
            ln = raw_ln.split("#", 1)[0].split(";", 1)[0].strip()
            if not ln:
                continue
            if ln.startswith("[") and ln.endswith("]"):
                section = ln.lower()
                continue
            if "=" not in ln:
                continue
            k, v = [x.strip() for x in ln.split("=", 1)]
            kl = k.lower()
            if kl == "reserved" and v:
                return None  # کانفیگ‌های WARP دارای Reserved روی sing-box اجرا می‌شوند
            if section == "[interface]":
                if kl == "privatekey":
                    priv_key = v
                elif kl == "address":
                    addrs = [a.strip() for a in v.split(",") if a.strip()]
            elif section == "[peer]":
                if kl == "publickey":
                    pub_key = v
                elif kl == "presharedkey":
                    psk = v
                elif kl == "endpoint":
                    endpoint = v
        if not priv_key or not pub_key or not endpoint:
            return None
        dns_clean = dns_ip if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", dns_ip) else "1.1.1.1"
        allowed_nets = [
            str(n)
            for n in ipaddress.IPv4Network("0.0.0.0/0").address_exclude(
                ipaddress.IPv4Network("1.0.0.1/32")
            )
        ]
        alt_dns = "8.8.8.8" if dns_clean != "8.8.8.8" else "1.1.1.1"
        lines = [
            "[Interface]",
            f"PrivateKey = {priv_key}",
            f"Address = {', '.join(addrs) if addrs else '10.0.0.2/32'}",
            f"DNS = {dns_clean}, {alt_dns}",
            f"MTU = {max(1200, min(1500, int(mtu)))}",
            "",
            "[Peer]",
            f"PublicKey = {pub_key}",
            f"Endpoint = {endpoint}",
            f"AllowedIPs = {', '.join(allowed_nets)}",
            "PersistentKeepalive = 25",
        ]
        if psk:
            lines.append(f"PresharedKey = {psk}")
        return "\n".join(lines) + "\n"

    def _start_native_wg(self, srv: dict, dns_addr: str, mtu: int) -> bool:
        wg_exe = get_app_dir() / "wireguard.exe"
        if os.name != "nt" or not wg_exe.exists():
            return False
        if self._state.get("splitApps"):
            return False
        dns_ip = dns_addr if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", (dns_addr or "").strip()) else "1.1.1.1"
        conf_text = self._build_native_wg_conf(srv["rawConfig"], dns_ip, mtu)
        if not conf_text:
            return False
        self._run_hidden([str(wg_exe), "/uninstalltunnelservice", WG_TUNNEL_NAME])
        time.sleep(0.4)
        rc = 1
        conf_path = None
        cand_dirs = []
        if is_portable_mode() and str(self._data_dir).isascii() and not str(self._data_dir).startswith(os.sep * 2):
            cand_dirs.append(self._data_dir / "wg_runtime")
        cand_dirs.append(Path(os.environ.get("ProgramData", str(self._data_dir))) / (f"{APP_NAME}_Portable" if is_portable_mode() else APP_NAME))
        for cdir in cand_dirs:
            try:
                cdir.mkdir(parents=True, exist_ok=True)
                cpath = cdir / f"{WG_TUNNEL_NAME}.conf"
                cpath.write_text(conf_text, encoding="utf-8")
                rc = self._run_hidden([str(wg_exe), "/installtunnelservice", str(cpath)])
                if rc == 0:
                    conf_path = cpath
                    self._wg_conf_path = cpath
                    break
                cpath.unlink(missing_ok=True)
            except Exception:
                continue
        if rc != 0 or conf_path is None:
            self._log_file.write_text(f"Native WireGuard install failed (rc={rc}), falling back to sing-box\n", encoding="utf-8")
            return False
        time.sleep(1.0)
        self._native_wg_active = True
        self._log_file.write_text(f"Native WireGuard-NT kernel tunnel started ({srv['name']}, MTU={mtu})\n", encoding="utf-8")
        return True

    def _stop_native_wg(self):
        if os.name != "nt":
            return
        wg_exe = get_app_dir() / "wireguard.exe"
        if wg_exe.exists() and self._native_wg_active:
            self._run_hidden([str(wg_exe), "/uninstalltunnelservice", WG_TUNNEL_NAME])
            time.sleep(0.2)
        self._native_wg_active = False
        for p_cand in (
            getattr(self, "_wg_conf_path", None),
            self._data_dir / "wg_runtime" / f"{WG_TUNNEL_NAME}.conf",
            Path(os.environ.get("ProgramData", str(self._data_dir))) / f"{APP_NAME}_Portable" / f"{WG_TUNNEL_NAME}.conf",
        ):
            if p_cand:
                try:
                    Path(p_cand).unlink(missing_ok=True)
                    if Path(p_cand).parent.name in ("wg_runtime", f"{APP_NAME}_Portable"):
                        Path(p_cand).parent.rmdir()
                except Exception:
                    pass

    def _capture_physical_interface(self):
        if os.name != "nt":
            return
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(("1.1.1.1", 80))
                local_ip = sock.getsockname()[0]
            finally:
                sock.close()
            if not local_ip or local_ip.startswith(("127.", "172.19.0.")):
                return
            dest_ip = struct.unpack("<I", socket.inet_aton("1.1.1.1"))[0]
            if_idx = ctypes.c_uint32(0)
            res = ctypes.windll.iphlpapi.GetBestInterface(ctypes.c_uint32(dest_ip), ctypes.byref(if_idx))
            if res == 0 and if_idx.value > 0:
                self._phys_if_index = int(if_idx.value)
                self._phys_ip = local_ip
        except Exception:
            pass

    def _detect_auto_mtu(self, proto: str) -> int:
        overhead = 80 if proto.upper() == "WIREGUARD" else 60
        candidates = (1452, 1392, 1322)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        def _probe(payload: int) -> int:
            try:
                r = subprocess.run(
                    ["ping", "-n", "1", "-f", "-l", str(payload), "-w", "450", "1.1.1.1"],
                    capture_output=True,
                    creationflags=flags,
                    timeout=0.9,
                )
                return payload if r.returncode == 0 else 0
            except Exception:
                return 0

        try:
            with ThreadPoolExecutor(max_workers=3) as ex:
                ok = [v for v in ex.map(_probe, candidates) if v > 0]
            if ok:
                return max(1280, min(1440, max(ok) + 28 - overhead))
        except Exception:
            pass
        return 1280 if proto.upper() == "WIREGUARD" else 1360

    def _resolve_local_direct_dns(self) -> str:
        candidates = []
        gw = self._phys_gw or self._detect_default_gateway()
        if gw and re.match(r"^\d{1,3}(\.\d{1,3}){3}$", gw):
            candidates.append(gw)
        candidates.extend(["8.8.8.8", "1.1.1.1", "217.218.127.127", "178.22.122.100"])
        for ip in candidates:
            if self._probe_udp_dns(ip, timeout=0.45) > 0:
                return ip
        return "8.8.8.8"

    def _ensure_windows_firewall_rules(self, singbox_bin: Path):
        if os.name != "nt":
            return
        fw_sfx = "Portable" if is_portable_mode() else ""
        targets = [(f"EcholicenseSingBox{fw_sfx}", str(singbox_bin))]
        if getattr(sys, "frozen", False):
            targets.append((f"EcholicenseApp{fw_sfx}", str(_get_outer_exe_path())))
        for rule_name, exe_path in targets:
            self._run_hidden(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule_name}"])
            for direction in ("in", "out"):
                self._run_hidden([
                    "netsh", "advfirewall", "firewall", "add", "rule",
                    f"name={rule_name}", f"dir={direction}", "action=allow",
                    f"program={exe_path}", "enable=yes", "profile=any"
                ])

    def _resolve_dns(self) -> tuple[str, str]:
        manual = (self._state.get("manualDns") or "").strip()
        if manual:
            return ("Manual DNS", manual)
        ad_suffix = " + AdBlock" if self._state.get("adBlocker") else ""
        providers = [
            (f"Cloudflare{ad_suffix}", "1.1.1.1", "tcp://1.1.1.1"),
            (f"Google{ad_suffix}", "8.8.8.8", "tcp://8.8.8.8"),
            (f"Quad9{ad_suffix}", "9.9.9.9", "tcp://9.9.9.9"),
        ]

        def _check(item):
            name, ip, doh = item
            try:
                with socket.create_connection((ip, 443), timeout=0.7):
                    return (name, doh)
            except Exception:
                return None

        try:
            with ThreadPoolExecutor(max_workers=3) as ex:
                for res in ex.map(_check, providers):
                    if res:
                        return res
        except Exception:
            pass
        return (f"Cloudflare{ad_suffix}", "tcp://1.1.1.1")


    def _detect_default_gateway(self) -> str | None:
        if os.name != "nt":
            return None
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = subprocess.check_output(
                ["route", "print", "0.0.0.0"],
                text=True,
                errors="ignore",
                creationflags=flags,
                timeout=3,
            )
            best = None
            best_metric = 999999
            for line in out.splitlines():
                m = re.match(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)", line)
                if m:
                    gw, iface_ip, metric = m.group(1), m.group(2), int(m.group(3))
                    if self._phys_ip and iface_ip == self._phys_ip:
                        return gw
                    if metric < best_metric:
                        best_metric = metric
                        best = gw
            return best
        except Exception:
            return None

    def _add_direct_probe_route(self):
        if os.name != "nt":
            return
        self._direct_route_active = False
        if os.name != "nt":
            return
        try:
            gw = self._phys_gw or self._detect_default_gateway()
            if gw:
                self._phys_gw = gw
                self._run_hidden(["route", "delete", "1.0.0.1"])
                cmd = ["route", "add", "1.0.0.1", "mask", "255.255.255.255", gw, "metric", "1"]
                if self._phys_if_index:
                    cmd.extend(["IF", str(self._phys_if_index)])
                rc = self._run_hidden(cmd)
                self._direct_route_active = (rc == 0)
        except Exception:
            self._direct_route_active = False

    def _remove_direct_probe_route(self):
        if os.name != "nt":
            return
        self._direct_route_active = False
        if os.name != "nt":
            return
        try:
            self._run_hidden(["route", "delete", "1.0.0.1"])
        except Exception:
            pass

    @staticmethod
    def _read_http_headers(sock: socket.socket) -> bytes:
        buf = bytearray()
        while len(buf) < 4096:
            chunk = sock.recv(512)
            if not chunk:
                break
            buf.extend(chunk)
            if b"\r\n\r\n" in buf:
                break
        return bytes(buf)

    @staticmethod
    def _read_first_line(sock: socket.socket) -> bytes:
        buf = bytearray()
        while len(buf) < 512:
            chunk = sock.recv(128)
            if not chunk:
                break
            buf.extend(chunk)
            if b"\n" in buf:
                break
        return bytes(buf)

    @staticmethod
    def _probe_tcp_connect(target_ip: str, port: int = 443, timeout: float = 1.3, bind_ip: str | None = None) -> int:
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if bind_ip:
                try:
                    sock.bind((bind_ip, 0))
                except Exception:
                    pass
            t0 = time.perf_counter()
            sock.connect((target_ip, port))
            return max(1, min(3000, int((time.perf_counter() - t0) * 1000)))
        except Exception:
            return -1
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    @staticmethod
    def _probe_udp_dns(target_ip: str, timeout: float = 1.3, bind_ip: str | None = None) -> int:
        sock = None
        try:
            query = (
                b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
                b"\x03one\x03one\x03one\x03one\x00\x00\x01\x00\x01"
            )
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(timeout)
            if bind_ip:
                try:
                    sock.bind((bind_ip, 0))
                except Exception:
                    pass
            t0 = time.perf_counter()
            sock.sendto(query, (target_ip, 53))
            data, _ = sock.recvfrom(256)
            if len(data) >= 12 and data[:2] == b"\x12\x34":
                return max(1, min(3000, int((time.perf_counter() - t0) * 1000)))
            return -1
        except Exception:
            return -1
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    @staticmethod
    def _probe_icmp_windows(target_ip: str, timeout_ms: int = 1200, bind_ip: str | None = None) -> int:
        if os.name != "nt":
            return -1
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            cmd = ["ping", "-n", "1", "-w", str(timeout_ms)]
            if bind_ip:
                cmd.extend(["-S", bind_ip])
            cmd.append(target_ip)
            out = subprocess.check_output(
                cmd,
                text=True,
                errors="ignore",
                creationflags=flags,
                timeout=2.2,
            )
            for line in out.splitlines():
                if "ttl=" in line.lower():
                    m = re.search(r"[=<]\s*(\d+)\s*ms", line, re.I)
                    if m:
                        return max(1, min(3000, int(m.group(1))))
            return -1
        except Exception:
            return -1

    def _probe_direct_ping(self, in_tun: bool) -> int:
        if not in_tun:
            ms = self._probe_tcp_connect("1.1.1.1", 443)
            if ms > 0:
                return ms
            ms = self._probe_icmp_windows("1.1.1.1")
            if ms > 0:
                return ms
            for ip, port in (("1.0.0.1", 443), ("8.8.8.8", 443)):
                ms = self._probe_tcp_connect(ip, port)
                if ms > 0:
                    return ms
            ms = self._probe_udp_dns("1.1.1.1")
            if ms > 0:
                return ms
            return self._probe_tcp_connect("1.1.1.1", 80)

        # در حالت TUN: 1.0.0.1 از تونل استثنا شده و مستقیم از کارت شبکه فیزیکی خارج می‌شود
        bip = self._phys_ip
        ms = self._probe_tcp_connect("1.0.0.1", 443, bind_ip=bip)
        if ms > 0:
            return ms
        ms = self._probe_icmp_windows("1.0.0.1", bind_ip=bip)
        if ms > 0:
            return ms
        ms = self._probe_udp_dns("1.0.0.1", bind_ip=bip)
        if ms > 0:
            return ms
        return self._probe_tcp_connect("1.0.0.1", 80, bind_ip=bip)

    def _probe_http_rtt(self, target_ip: str, proxy_port: int | None = None, timeout: float = 1.8, path: str = "/cdn-cgi/trace") -> int:
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            if proxy_port:
                sock.connect(("127.0.0.1", int(proxy_port)))
                sock.sendall(f"CONNECT {target_ip}:80 HTTP/1.1\r\nHost: {target_ip}:80\r\n\r\n".encode())
                conn_hdr = self._read_http_headers(sock)
                if b"200" not in conn_hdr:
                    return -1
                tcp_ms = -1
            else:
                t_c0 = time.perf_counter()
                sock.connect((target_ip, 80))
                tcp_ms = max(1, int((time.perf_counter() - t_c0) * 1000))

            t_f0 = time.perf_counter()
            sock.sendall(f"HEAD {path} HTTP/1.1\r\nHost: {target_ip}\r\nConnection: keep-alive\r\n\r\n".encode())
            h1 = self._read_http_headers(sock)
            first_ms = max(1, int((time.perf_counter() - t_f0) * 1000))
            if not h1:
                return tcp_ms if tcp_ms > 0 else -1

            if b"connection: close" not in h1.lower():
                t0 = time.perf_counter()
                sock.sendall(f"HEAD {path} HTTP/1.1\r\nHost: {target_ip}\r\nConnection: close\r\n\r\n".encode())
                l2 = self._read_first_line(sock)
                if l2.startswith(b"HTTP/"):
                    return max(1, min(3000, int((time.perf_counter() - t0) * 1000)))

            if tcp_ms > 0 and not proxy_port:
                return min(3000, tcp_ms)
            return max(15, min(3000, first_ms // 2))
        except Exception:
            return -1
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def _probe_vpn_ping(self, mode: str) -> int:
        if mode == "proxy":
            ms = self._probe_http_rtt("1.1.1.1", proxy_port=self._active_port)
            if ms > 0:
                return ms
            return self._probe_http_rtt("cp.cloudflare.com", proxy_port=self._active_port, path="/generate_204")

        ms = self._probe_http_rtt("1.1.1.1")
        if ms > 0:
            return ms
        ms = self._probe_http_rtt("cp.cloudflare.com", path="/generate_204")
        if ms > 0:
            return ms
        if not getattr(self, "_native_wg_active", False) and self._active_port:
            ms = self._probe_http_rtt("1.1.1.1", proxy_port=self._active_port)
            if ms > 0:
                return ms
        return self._probe_udp_dns("1.1.1.1")

    @staticmethod
    def _calc_jitter(samples: list[int]) -> int:
        valid = [x for x in samples if x > 0][-12:]
        if len(valid) < 2:
            return -1
        ewma = float(abs(valid[1] - valid[0]))
        for i in range(2, len(valid)):
            ewma = ewma * 0.70 + float(abs(valid[i] - valid[i - 1])) * 0.30
        return int(round(ewma))

    @staticmethod
    def _calc_loss(attempts: list[bool]) -> int:
        win = attempts[-10:]
        if len(win) < 2:
            return 0
        failed = sum(1 for ok in win if not ok)
        return max(0, min(100, int(round((failed * 100.0) / len(win)))))

    @staticmethod
    def _median_ping(history: list[int] | None, current: int) -> int:
        valid = sorted(x for x in (history or []) if x > 0)[-6:]
        if not valid:
            return current
        mid = len(valid) // 2
        if len(valid) % 2 == 1:
            return valid[mid]
        return int(round((valid[mid - 1] + valid[mid]) / 2.0))

    @staticmethod
    def _session_floor(history: list[int] | None, fallback: int) -> int:
        valid = sorted(x for x in (history or []) if x > 0)
        if not valid:
            return fallback
        return valid[1] if len(valid) >= 4 else valid[0]

    _FAR_FLAGS = ("🇺🇸", "🇨🇦", "🇧🇷", "🇦🇷", "🇲🇽", "🇯🇵", "🇸🇬", "🇰🇷", "🇦🇺", "🇭🇰")
    _NEAR_FLAGS = ("🇩🇪", "🇳🇱", "🇨🇭", "🇬🇧", "🇫🇷", "🇫🇮", "🇸🇪", "🇵🇱", "🇦🇹", "🇮🇹", "🇪🇸", "🇹🇷", "🇦🇪")
    _FAR_RE = re.compile(
        r"(^|[^a-zA-Z])(us|usa|ca|jp|sg|au|kr|br)([^a-zA-Z]|$)|united\s*states|america|canada|brazil|japan|singapore|australia|korea|hong\s*kong|new\s*york|los\s*angeles|dallas|miami|chicago|seattle|ashburn|virginia|washington|california|texas|silicon|toronto|montreal|vancouver|tokyo|seoul|sydney|آمریکا|امریکا|کانادا|ژاپن|سنگاپور|استرالیا|برزیل|کره|نیویورک|شیکاگو|دالاس",
        re.I,
    )
    _NEAR_RE = re.compile(
        r"(^|[^a-zA-Z])(de|nl|ch|uk|tr|ae|fr|fi|se|at)([^a-zA-Z]|$)|germany|frankfurt|falkenstein|nuremberg|netherlands|amsterdam|switzerland|zurich|london|england|france|paris|finland|helsinki|sweden|poland|austria|vienna|italy|spain|turkey|istanbul|uae|dubai|emirates|آلمان|المان|فرانکفورت|هلند|سوئیس|سوییس|انگلیس|لندن|فرانسه|فنلاند|ترکیه|استانبول|امارات|دبی",
        re.I,
    )

    @classmethod
    def _is_far_server(cls, name: str) -> bool:
        if not name:
            return False
        if any(f in name for f in cls._FAR_FLAGS):
            return True
        return bool(cls._FAR_RE.search(name))

    @classmethod
    def _is_near_server(cls, name: str) -> bool:
        if not name:
            return False
        if any(f in name for f in cls._NEAR_FLAGS):
            return True
        return bool(cls._NEAR_RE.search(name))

    @classmethod
    def _eval_quality(
        cls,
        is_conn: bool,
        d_ms: int,
        d_jit: int,
        v_ms: int,
        v_jit: int,
        srv_name: str = "",
        d_hist: list[int] | None = None,
        v_hist: list[int] | None = None,
        d_attempts: list[bool] | None = None,
        v_attempts: list[bool] | None = None,
    ) -> dict:
        d_med = cls._median_ping(d_hist, d_ms)
        v_med = cls._median_ping(v_hist, v_ms)
        d_floor = cls._session_floor(d_hist, d_med)
        v_floor = cls._session_floor(v_hist, v_med)
        d_loss = cls._calc_loss(d_attempts or [])
        v_loss = cls._calc_loss(v_attempts or []) if is_conn else 0

        delta_ms = (v_med - d_med) if (is_conn and d_med > 0 and v_med > 0) else None
        delta_jit = (v_jit - d_jit) if (is_conn and d_jit >= 0 and v_jit >= 0) else None

        d_tail = (d_attempts or [])[-3:]
        v_tail = (v_attempts or [])[-3:]
        d_dead = (len(d_tail) == 3 and not any(d_tail))
        v_dead = is_conn and (len(v_tail) == 3 and not any(v_tail))

        if (not is_conn and (d_dead or d_med <= 0)) or (is_conn and v_dead and d_dead):
            return {
                "score": 0, "level": "offline",
                "fa": "عدم پاسخ از 1.1.1.1 (قطعی اینترنت)", "en": "1.1.1.1 Unreachable (Offline)",
                "deltaMs": None, "deltaJitter": None, "lossPct": v_loss if is_conn else d_loss, "congMs": 0,
            }

        if not is_conn:
            j = max(0, d_jit)
            d_cong = max(0, d_med - d_floor) if (d_med > 0 and d_floor > 0) else 0
            score = max(12, min(98, int(round(
                97.0 - max(0, d_med - 95) * 0.28 - max(0, j - 12) * 1.15 - max(0, d_cong - 18) * 0.35 - d_loss * 1.8
            ))))
            if d_loss >= 20:
                return {"score": min(42, score), "level": "poor", "fa": "پکت‌لاس بالا روی اینترنت کاربر", "en": "User ISP: High Packet Loss", "deltaMs": None, "deltaJitter": None, "lossPct": d_loss, "congMs": d_cong}
            if score >= 85:
                return {"score": score, "level": "excellent", "fa": "اینترنت کاربر عالی و پایدار", "en": "User ISP: Excellent & Stable", "deltaMs": None, "deltaJitter": None, "lossPct": d_loss, "congMs": d_cong}
            if score >= 68:
                return {"score": score, "level": "good", "fa": "اینترنت کاربر خوب (آماده اتصال)", "en": "User ISP: Good (Ready)", "deltaMs": None, "deltaJitter": None, "lossPct": d_loss, "congMs": d_cong}
            if score >= 45:
                return {"score": score, "level": "fair", "fa": "نوسان متوسط روی اینترنت کاربر", "en": "User ISP: Moderate Jitter", "deltaMs": None, "deltaJitter": None, "lossPct": d_loss, "congMs": d_cong}
            return {"score": score, "level": "poor", "fa": "اختلال و نوسان بالا روی اینترنت کاربر", "en": "User ISP: High Instability", "deltaMs": None, "deltaJitter": None, "lossPct": d_loss, "congMs": d_cong}

        if v_dead:
            return {"score": 12, "level": "poor", "fa": "تونل VPN پاسخ نمی‌دهد • تعویض سرور لازم است", "en": "VPN Tunnel Timeout • Switch Server", "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": 0}

        if v_med <= 0:
            return {"score": 40, "level": "fair", "fa": "در حال سنجش دقیق پینگ داخل VPN...", "en": "Measuring VPN ping...", "deltaMs": None, "deltaJitter": None, "lossPct": v_loss, "congMs": 0}

        dj = max(0, d_jit)
        vj = max(0, v_jit)
        v_cong = max(0, v_med - v_floor) if v_floor > 0 else 0

        if d_loss >= 20 or (d_med > 0 and (d_med > 235 or dj > 48)):
            isp_score = max(14, min(44, int(round(44.0 - d_loss * 0.6 - max(0, dj - 48) * 0.5))))
            return {
                "score": isp_score, "level": "poor",
                "fa": "افت کیفیت از اینترنت پایه شماست (نوسان یا پکت‌لاس نت کاربر)",
                "en": "ISP Issue (Unstable Base Internet)",
                "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": max(d_loss, v_loss), "congMs": v_cong,
            }

        explicit_far = cls._is_far_server(srv_name)
        explicit_near = (not explicit_far) and cls._is_near_server(srv_name)
        s_delta = (v_med - d_med) if d_med > 0 else (v_med - 95)
        inferred_far = (not explicit_far) and (not explicit_near) and (85 <= s_delta <= 230) and (v_cong <= 22) and (vj <= 20) and (v_loss == 0)
        is_long_dist = explicit_far or inferred_far

        geo_allowance = 150 if explicit_far else (135 if inferred_far else 65)
        excess_lat = max(0, s_delta - geo_allowance)
        net_jit = max(0, vj - dj // 2) if d_jit >= 0 else vj
        score = max(12, min(98, int(round(
            97.0 - excess_lat * 0.30 - max(0, v_cong - 18) * 0.38 - max(0, net_jit - 12) * 1.25 - v_loss * 1.85
        ))))

        if v_loss >= 20:
            return {"score": min(42, score), "level": "poor", "fa": "پکت‌لاس روی مسیر VPN بالاست • سرور دیگری تست کنید", "en": "High VPN Packet Loss • Try another server", "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": v_cong}
        if score >= 85:
            return {
                "score": score, "level": "excellent",
                "fa": "کیفیت عالی (سرور دوربرد) • پایدار و بدون نوسان" if is_long_dist else "کیفیت عالی • پینگ و نوسان کاملاً پایدار",
                "en": "Excellent (Long-Distance) • Stable Low Jitter" if is_long_dist else "Excellent • Stable Low Jitter",
                "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": v_cong,
            }
        if score >= 68:
            return {
                "score": score, "level": "good",
                "fa": "کیفیت خوب (مسیر دوربرد) • اتصال پایدار" if is_long_dist else "کیفیت خوب • مسیر VPN پایدار",
                "en": "Good (Long-Distance) • Stable Route" if is_long_dist else "Good • Stable VPN Route",
                "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": v_cong,
            }
        if score >= 45:
            return {
                "score": score, "level": "fair",
                "fa": "کیفیت متوسط • کمی شلوغی یا نوسان روی مسیر" if (v_cong > 40 or vj > 32) else "کیفیت متوسط • برای پینگ کمتر سرور نزدیک‌تر انتخاب کنید",
                "en": "Fair • Moderate Route Congestion/Jitter" if (v_cong > 40 or vj > 32) else "Fair • Pick a closer server for lower ping",
                "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": v_cong,
            }
        return {
            "score": score, "level": "poor",
            "fa": "نوسان یا تراکم مسیر بالاست • سرور خلوت‌تر انتخاب کنید",
            "en": "High Congestion/Jitter • Switch to a less crowded server",
            "deltaMs": delta_ms, "deltaJitter": delta_jit, "lossPct": v_loss, "congMs": v_cong,
        }

    def _live_ping_loop(self):
        time.sleep(0.4)
        last_srv_id = None
        while not self._quitting:
            try:
                is_conn = self._state.get("connectionState") == "CONNECTED"
                mode = _echo_nn(self._state.get("mode"), "tun")
                cur_srv_id = self._state.get("activeServerId") if is_conn else None
                if cur_srv_id != last_srv_id:
                    last_srv_id = cur_srv_id
                    self._vpn_hist = []
                    self._vpn_attempts = []

                if not is_conn:
                    self._phys_gw = self._detect_default_gateway() or self._phys_gw
                    d_ms = self._probe_direct_ping(in_tun=False)
                    v_ms = -1
                    self._vpn_hist = []
                    self._vpn_attempts = []
                elif mode == "proxy":
                    d_ms = self._probe_direct_ping(in_tun=False)
                    v_ms = self._probe_vpn_ping("proxy")
                else:
                    v_ms = self._probe_vpn_ping("tun")
                    d_ms = self._probe_direct_ping(in_tun=True)

                self._direct_attempts = (self._direct_attempts + [d_ms > 0])[-10:]
                if d_ms > 0:
                    self._direct_hist = (self._direct_hist + [d_ms])[-16:]
                if is_conn:
                    self._vpn_attempts = (self._vpn_attempts + [v_ms > 0])[-10:]
                    if v_ms > 0:
                        self._vpn_hist = (self._vpn_hist + [v_ms])[-16:]

                d_jit = self._calc_jitter(self._direct_hist)
                v_jit = self._calc_jitter(self._vpn_hist) if is_conn else -1
                active_srv = self._get_active_server() if is_conn else None
                srv_name = (active_srv or {}).get("name") or ""
                q = self._eval_quality(
                    is_conn,
                    d_ms,
                    d_jit,
                    v_ms if is_conn else -1,
                    v_jit,
                    srv_name=srv_name,
                    d_hist=self._direct_hist,
                    v_hist=self._vpn_hist if is_conn else [],
                    d_attempts=self._direct_attempts,
                    v_attempts=self._vpn_attempts if is_conn else [],
                )

                with self._ping_lock:
                    self._live_ping = {
                        "directMs": d_ms,
                        "directJitter": d_jit,
                        "directHistory": list(self._direct_hist),
                        "vpnMs": v_ms if is_conn else -1,
                        "vpnJitter": v_jit if is_conn else -1,
                        "vpnHistory": list(self._vpn_hist) if is_conn else [],
                        "deltaMs": q["deltaMs"],
                        "deltaJitter": q["deltaJitter"],
                        "packetLossPct": _echo_nn(q.get("lossPct"), 0),
                        "congestionMs": _echo_nn(q.get("congMs"), 0),
                        "qualityScore": q["score"],
                        "qualityLevel": q["level"],
                        "qualityFa": q["fa"],
                        "qualityEn": q["en"],
                    }
                # Smart Failover: جابه‌جایی خودکار هنگام قطعی متوالی تونل
                if self._state.get("connectionState") == "CONNECTED" and _echo_nn(self._state.get("smartFailover"), True):
                    if time.time() - self._connected_at >= 12.0:
                        if (self._live_ping.get("vpnMs") or -1) <= 0:
                            self._failover_streak += 1
                        else:
                            self._failover_streak = 0
                        if self._failover_streak >= 3 and (time.time() - self._last_failover_ts) >= 45.0:
                            nxt = self._pick_failover_server()
                            if nxt:
                                self._last_failover_ts = time.time()
                                self._failover_streak = 0
                                self._state["activeServerId"] = nxt["id"]
                                self._state["statusMessage"] = f"Failover → {_echo_nn(nxt.get('name'), 'Server')}"
                                self._show_windows_toast("Echolicense Smart Failover", f"Switching to {_echo_nn(nxt.get('name'), 'backup server')}...")
                                threading.Thread(target=self.connect, daemon=True).start()
                    else:
                        self._failover_streak = 0
                else:
                    self._failover_streak = 0
            except Exception:
                pass
            time.sleep(2.5)

    @staticmethod
    def _ver_tuple(raw: str) -> tuple[int, int, int]:
        clean = (raw or "").strip().lower().lstrip("v")
        out = []
        for part in clean.split("."):
            digits = "".join(ch for ch in part if ch.isdigit())
            out.append(int(digits) if digits else 0)
        while len(out) < 3:
            out.append(0)
        return (out[0], out[1], out[2])

    @staticmethod
    def _parse_iso_epoch(raw: str) -> int:
        if not raw:
            return 0
        try:
            from datetime import datetime
            return int(datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).timestamp())
        except Exception:
            return 0

    def _http_fetch_json(self, url: str, timeout: int = 12) -> dict:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json, */*",
            "Cache-Control": "no-cache",
        }
        last_err = None
        try:
            import requests
            for verify_flag in (True, False):
                for no_proxy in (False, True):
                    try:
                        kw = {"headers": headers, "timeout": timeout, "verify": verify_flag}
                        if no_proxy:
                            kw["proxies"] = {"http": "", "https": ""}
                        r = requests.get(url, **kw)
                        r.raise_for_status()
                        return r.json()
                    except Exception as e:
                        last_err = e
        except ImportError:
            pass

        for ctx in (ssl.create_default_context(), ssl._create_unverified_context()):
            for no_proxy in (False, True):
                try:
                    req = urllib.request.Request(url, headers=headers)
                    if no_proxy:
                        opener = urllib.request.build_opener(
                            urllib.request.ProxyHandler({}),
                            urllib.request.HTTPSHandler(context=ctx),
                        )
                        with opener.open(req, timeout=timeout) as resp:
                            return json.loads(resp.read().decode("utf-8"))
                    else:
                        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                            return json.loads(resp.read().decode("utf-8"))
                except Exception as e:
                    last_err = e

        raise RuntimeError(str(last_err or "network error"))

    def _fetch_update_metadata(self) -> tuple[dict | None, str]:
        errs = []
        is_arm = platform.machine().lower() in ("arm64", "aarch64")
        try:
            url = f"https://app.echolicense.ai/downloads/latest.json?t={int(time.time() // 60)}"
            data = self._http_fetch_json(url, timeout=12)
            tag = data.get("tag") or ""
            if IS_MACOS:
                item = (data.get("macos_arm") if is_arm else data.get("macos_intel")) or data.get("macos_arm") or data.get("macos_intel") or {}
                default_name = f"Echolicense-macOS-{'AppleSilicon' if is_arm else 'Intel'}-{tag}.dmg"
            else:
                item = data.get("windows") or {}
                default_name = f"Echolicense-Windows-Setup-{tag}.exe"
            rel_url = item.get("url") or ""
            if tag and rel_url:
                full_url = rel_url if rel_url.startswith("http") else f"https://app.echolicense.ai{rel_url}"
                return {
                    "tag": tag,
                    "url": full_url,
                    "name": item.get("name") or default_name,
                    "sizeMb": float(item.get("size_mb") or 0.0),
                    "updatedAt": item.get("updated_at") or "",
                }, ""
            errs.append("empty latest.json")
        except Exception as e:
            errs.append(f"site: {type(e).__name__}")

        try:
            rel = self._http_fetch_json("https://api.github.com/repos/Rockst4r4/V2Echo/releases/latest", timeout=12)
            tag = rel.get("tag_name") or ""
            for a in rel.get("assets") or []:
                nm = a.get("name") or ""
                if IS_MACOS:
                    pat = r"macos.*(applesilicon|arm64).*\.dmg$" if is_arm else r"macos.*(intel|amd64|x64).*\.dmg$"
                    matched = bool(re.search(pat, nm, re.I))
                else:
                    matched = bool(re.search(r"windows.*setup.*\.exe$", nm, re.I) or re.search(r"windows.*\.exe$", nm, re.I))
                if matched:
                    return {
                        "tag": tag,
                        "url": a.get("browser_download_url") or "",
                        "name": nm,
                        "sizeMb": round(int(a.get("size") or 0) / 1048576.0, 1),
                        "updatedAt": a.get("updated_at") or "",
                    }, ""
            errs.append("no dmg asset" if IS_MACOS else "no exe asset")
        except Exception as e:
            errs.append(f"gh: {type(e).__name__}")

        return None, " | ".join(errs)[:70]

    def check_app_update(self, silent: bool = False) -> dict:
        with self._update_lock:
            if self._update_state.get("downloading"):
                return self.get_state()
            if not silent:
                self._update_state["checking"] = True
                self._update_state["statusFa"] = "در حال بررسی آخرین نسخه..."
                self._update_state["statusEn"] = "Checking for updates..."

        res = self._fetch_update_metadata()
        if isinstance(res, tuple):
            info, err_msg = res
        else:
            info, err_msg = res, ""

        notify_tag = None
        with self._update_lock:
            self._update_state["checking"] = False
            if not info:
                if not silent:
                    detail = f" ({err_msg})" if err_msg else ""
                    self._update_state["statusFa"] = f"خطا در ارتباط با سرور آپدیت{detail}"
                    self._update_state["statusEn"] = f"Failed to reach update server{detail}"
            else:
                r_ver = self._ver_tuple(info["tag"])
                l_ver = self._ver_tuple(APP_VERSION)
                r_epoch = self._parse_iso_epoch(info.get("updatedAt") or "")
                has_upd = (r_ver > l_ver) or (r_ver == l_ver and BUILD_EPOCH > 0 and r_epoch > BUILD_EPOCH + 600)
                self._update_state.update({
                    "available": bool(has_upd),
                    "latestTag": info["tag"],
                    "downloadUrl": info["url"],
                    "fileName": info["name"],
                    "sizeMb": info["sizeMb"],
                    "statusFa": f"نسخه جدید {info['tag']} آماده نصب است" if has_upd else f"شما روی آخرین نسخه ({info['tag']}) هستید",
                    "statusEn": f"Update {info['tag']} is ready to install" if has_upd else f"You are on the latest version ({info['tag']})",
                })
                if has_upd:
                    upd_key = f"{info['tag']}|{info.get('updatedAt') or ''}"
                    if self._state.get("lastNotifiedUpdateKey") != upd_key:
                        self._state["lastNotifiedUpdateKey"] = upd_key
                        self._save_state()
                        notify_tag = info["tag"]

        if notify_tag:
            is_fa = self._state.get("language") == "fa"
            t_title = "نسخه جدید اکولایسنس منتشر شد" if is_fa else "New Echolicense Update Available"
            t_msg = (
                f"نسخه {notify_tag} آماده نصب است. روی آیکون آپدیت بالای برنامه کلیک کنید."
                if is_fa
                else f"Version {notify_tag} is ready. Click the update icon in the top bar."
            )
            try:
                self._show_windows_toast(t_title, t_msg)
            except Exception:
                pass
        return self.get_state()

    def start_app_update(self) -> dict:
        import webbrowser
        with self._update_lock:
            url = (self._update_state.get("downloadUrl") or "").strip()
            if not url:
                url = "https://app.echolicense.ai/"
            self._update_state["downloading"] = False
            self._update_state["progress"] = 0
            self._update_state["statusFa"] = "لینک دانلود مستقیم در مرورگر باز شد"
            self._update_state["statusEn"] = "Direct download opened in browser"

        try:
            webbrowser.open(url)
        except Exception:
            try:
                if os.name == "nt":
                    (subprocess.Popen(["open", str(url)]) if IS_MACOS else os.startfile(url))
            except Exception as exc:
                with self._update_lock:
                    self._update_state["statusFa"] = f"خطا در باز کردن مرورگر: {exc}"
                    self._update_state["statusEn"] = f"Failed to open browser: {exc}"
        return self.get_state()

    def _background_loops(self):
        time.sleep(1.5)
        self._fetch_announcement()
        threading.Thread(target=self.check_app_update, kwargs={'silent': True}, daemon=True).start()
        if self._state.get("autoConnect") and self._state.get("activeServerId"):
            self.toggle_connect()
        last_sub_sync = time.time()
        last_notif_sync = time.time()
        last_upd_sync = time.time()
        self._check_traffic_alert()
        while True:
            time.sleep(2)
            now = time.time()
            self._poll_pending_deeplink()
            if now - last_notif_sync >= 20:
                last_notif_sync = now
                self._fetch_announcement()
            if now - last_upd_sync >= 1800:
                last_upd_sync = now
                try:
                    self.check_app_update(silent=True)
                except Exception:
                    pass
            if now - last_sub_sync >= 12 * 3600:
                last_sub_sync = now
                active_sub = self._get_active_sub()
                if active_sub:
                    try:
                        self._sync_sub_url(active_sub["url"])
                    except Exception:
                        pass

    def _delayed_fetch_announcement(self):
        time.sleep(2.0)
        self._fetch_announcement()

    def _show_windows_toast(self, title: str, message: str):
        if IS_MACOS and macos_support:
            macos_support.send_notification(title, message)
            return
        if os.name != "nt":
            return
        if self._tray is not None:
            try:
                self._tray.notify((message or "New notification")[:250], (title or "Echolicense VPN")[:63])
            except Exception:
                pass
        def _worker():
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "Add-Type -AssemblyName System.Drawing;"
                "$n = New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon = [System.Drawing.SystemIcons]::Information;"
                "$n.Visible = $true;"
                "$n.BalloonTipTitle = $env:ECHO_NOTIF_TITLE;"
                "$n.BalloonTipText = $env:ECHO_NOTIF_MSG;"
                "$n.ShowBalloonTip(8000);"
                "Start-Sleep -Seconds 9;"
                "$n.Dispose();"
            )
            env = dict(os.environ)
            env["ECHO_NOTIF_TITLE"] = (title or "Echolicense VPN")[:63]
            env["ECHO_NOTIF_MSG"] = (message or "New notification")[:250]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                subprocess.run(
                    ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                    env=env,
                    capture_output=True,
                    creationflags=flags,
                    timeout=14,
                )
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def _fetch_announcement(self):
        ts = int(time.time())
        endpoints = (
            f"{ANNOUNCEMENT_URL}?nocache={ts}",
            f"https://cdn.jsdelivr.net/gh/Rockst4r4/V2Echo@main/announcements.json?nocache={ts}",
        )
        proxy_attempts = []
        if self._state.get("connectionState") == "CONNECTED" and not getattr(self, "_native_wg_active", False):
            proxy_url = f"http://127.0.0.1:{self._active_port}"
            proxy_attempts.append({"http": proxy_url, "https": proxy_url})
        proxy_attempts.append(None)

        data = None
        last_err = ""
        for url in endpoints:
            for proxies in proxy_attempts:
                try:
                    r = requests.get(
                        url,
                        proxies=proxies,
                        timeout=6,
                        headers={"Cache-Control": "no-cache, no-store", "Pragma": "no-cache"},
                    )
                    if r.status_code == 200:
                        parsed = r.json()
                        if isinstance(parsed, dict):
                            data = parsed
                            break
                    else:
                        last_err = f"HTTP {r.status_code}"
                except Exception as ex:
                    last_err = str(ex)
            if data is not None:
                break

        if not isinstance(data, dict):
            if hasattr(self, "_append_log"):
                self._append_log(f"[NOTIF] Fetch failed: {last_err}")
            return

        self._state["botUsername"] = data.get("bot_username") or "echopress_bot"
        target = str(data.get("target") or "all").lower()
        if target not in ("all", "pc"):
            self._state["announcement"] = None
            return

        aid = int(data.get("id") or 0)
        active = bool(data.get("active"))
        show_banner = _echo_nn(data.get("show_banner"), True) is not False
        push_enabled = _echo_nn(data.get("push_notification"), True) is not False

        if active and show_banner and aid > 0 and aid != int(self._state.get("dismissedAnnouncementId") or 0):
            self._state["announcement"] = data
        else:
            self._state["announcement"] = None

        last_notified = int(self._state.get("lastNotifiedId") or 0)
        title = str(data.get("title") or "").strip()
        msg = str(data.get("message") or "").strip()
        promo = str(data.get("promo_code") or "").strip()
        if promo:
            msg = f"{msg} | Code: {promo}" if msg else f"Promo Code: {promo}"

        if active and push_enabled and aid > last_notified and title:
            self._state["lastNotifiedId"] = aid
            self._save_state()
            if hasattr(self, "_append_log"):
                self._append_log(f"[NOTIF] Triggered ID #{aid}: {title}")
            self._show_windows_toast(title, msg)


    def _get_active_sub(self):
        sid = self._state.get("activeSubId")
        return next((s for s in self._state["subscriptions"] if s["id"] == sid), None)

    def _get_active_server(self):
        sid = self._state.get("activeServerId")
        return next((s for s in self._state["servers"] if s["id"] == sid), None)

    def _fetch_sub_text_and_headers(self, url: str) -> tuple[str, dict]:
        from urllib.parse import urlparse, urlunparse, quote
        parsed = urlparse(url.strip())
        host = parsed.hostname or ""
        base_headers = dict(get_device_headers())
        base_headers.setdefault("User-Agent", "v2rayNG/1.9.15")
        base_headers["Accept"] = "*/*"
        base_headers["Cache-Control"] = "no-cache"

        # 1. تلاش استاندارد روی IPv4 (بدون پروکسی معلق)
        for no_proxy in (False, True):
            try:
                kw = {"headers": base_headers, "timeout": 14, "allow_redirects": True}
                if no_proxy:
                    kw["proxies"] = {"http": "", "https": ""}
                r = requests.get(url.strip(), **kw)
                r.raise_for_status()
                if r.text and r.text.strip():
                    return r.text, dict(r.headers)
            except Exception:
                pass

        # 2. دور زدن DNS مودم (مخابرات/فیبر نوری) از طریق DoH مستقیم به 1.1.1.1 و 8.8.8.8
        if host and not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host):
            for doh_url in (
                f"https://1.1.1.1/dns-query?name={quote(host)}&type=A",
                f"https://8.8.8.8/resolve?name={quote(host)}&type=A",
            ):
                try:
                    dr = requests.get(
                        doh_url,
                        headers={"Accept": "application/dns-json", "User-Agent": "Mozilla/5.0"},
                        proxies={"http": "", "https": ""},
                        timeout=6,
                    )
                    ans = dr.json().get("Answer") or []
                    ips = [a["data"].strip() for a in ans if a.get("type") == 1 and a.get("data")]
                    for ip in ips:
                        try:
                            netloc = ip if not parsed.port else f"{ip}:{parsed.port}"
                            ip_url = urlunparse(parsed._replace(netloc=netloc))
                            h2 = dict(base_headers)
                            h2["Host"] = host
                            r = requests.get(
                                ip_url,
                                headers=h2,
                                proxies={"http": "", "https": ""},
                                verify=False,
                                timeout=14,
                                allow_redirects=True,
                            )
                            r.raise_for_status()
                            if r.text and r.text.strip():
                                return r.text, dict(r.headers)
                        except Exception:
                            pass
                except Exception:
                    pass

        # 3. اگر VPN روی سیستم متصل است، دریافت از طریق پروکسی محلی
        if self._state.get("connectionState") == "CONNECTED" and self._active_port:
            px = f"http://127.0.0.1:{self._active_port}"
            r = requests.get(
                url.strip(),
                headers=base_headers,
                proxies={"http": px, "https": px},
                timeout=16,
                allow_redirects=True,
            )
            r.raise_for_status()
            return r.text, dict(r.headers)

        raise RuntimeError("Unable to reach subscription server")

    def _sync_sub_url(self, url: str) -> dict:
        body_text, resp_headers = self._fetch_sub_text_and_headers(url)
        hdr = resp_headers.get("Subscription-Userinfo") or resp_headers.get("subscription-userinfo") or ""
        info = parse_userinfo(hdr)
        servers = parse_servers(body_text)
        if not servers:
            raise RuntimeError("No valid servers returned in subscription")
        self._state["subInfo"] = info
        self._state["servers"] = servers
        if servers:
            self._state["activeServerId"] = servers[0]["id"]
        self._state["statusMessage"] = f"{len(servers)} servers ready"
        self._save_state()
        self._check_traffic_alert()
        return self.get_state()

    def _cleanup_on_exit(self):
        self.disconnect()
        self._clear_killswitch_rules()

    def get_state(self) -> dict:
        now = time.time()
        net = psutil.net_io_counters()
        dt = max(0.2, now - self._last_net_ts)
        down_kbps = int(max(0, net.bytes_recv - self._last_net.bytes_recv) / 1024 / dt)
        up_kbps = int(max(0, net.bytes_sent - self._last_net.bytes_sent) / 1024 / dt)
        self._last_net = net
        self._last_net_ts = now

        _bg_proc = self._proc
        if _bg_proc is not None and self._state.get("connectionState") != "CONNECTING":
            if _echo_proc_exited(_bg_proc) and self._proc is _bg_proc:
                self._proc = None
                self._state["connectionState"] = "DISCONNECTED"
            self._set_windows_proxy(False)

        connected_sec = int(now - self._connected_at) if self._state["connectionState"] == "CONNECTED" else 0
        out = dict(self._state)
        out["downKbps"] = down_kbps if self._state["connectionState"] == "CONNECTED" else 0
        out["upKbps"] = up_kbps if self._state["connectionState"] == "CONNECTED" else 0
        out["connectedSeconds"] = connected_sec
        with self._ping_lock:
            out["livePing"] = dict(self._live_ping)
        with self._update_lock:
            out["appUpdate"] = dict(self._update_state)
        out["platform"] = "macos" if IS_MACOS else "windows"
        out["privacyGuard"] = self.get_privacy_guard()
        self._sync_tray()
        return out

    def toggle_connect(self) -> dict:
        _echo_lk = _echo_op_lock(self)
        if not _echo_lk.acquire(blocking=False):
            return self.get_state()
        try:
            if self._state["connectionState"] in ("CONNECTED", "CONNECTING"):
                return self.disconnect()
            return self.connect()
        finally:
            _echo_lk.release()

    def connect(self) -> dict:
        with _echo_op_lock(self):
            try:
                return self._connect_impl()
            except Exception as exc:
                self._state["connectionState"] = "ERROR"
                self._state["statusMessage"] = f"Error: {exc}"
                try:
                    _prev_core = self._log_file.read_text(encoding="utf-8", errors="ignore").strip() if self._log_file.exists() else ""
                    _tb_txt = _echo_tb_mod.format_exc()
                    _err_hdr = f"Connect exception: {exc}\n{_tb_txt}\n"
                    _err_body = (_prev_core + "\n\n" + _err_hdr) if _prev_core else _err_hdr
                    self._log_file.write_text(_err_body, encoding="utf-8")
                except Exception:
                    pass
                return self.get_state()

    def _connect_impl(self) -> dict:
        srv = self._get_active_server()
        if not srv:
            self._state["statusMessage"] = "Add a subscription or config first"
            return self.get_state()

        singbox_name = "sing-box" if IS_MACOS else "sing-box.exe"
        singbox_bin = get_app_dir() / singbox_name
        if not singbox_bin.exists():
            self._state["statusMessage"] = f"{singbox_name} not found next to app"
            return self.get_state()

        self.disconnect(keep_killswitch=True)
        time.sleep(0.15)
        self._capture_physical_interface()
        self._state["connectionState"] = "CONNECTING"
        self._state["statusMessage"] = "Optimizing DNS & MTU..."

        dns_name, dns_addr = self._resolve_dns()
        mtu = self._detect_auto_mtu(str(srv.get("protocol") or "")) if self._state.get("autoMtu") else int(_echo_nn(self._state.get("mtu"), 1360))
        self._state["activeDns"] = dns_name
        self._state["mtu"] = mtu

        self._active_port = find_free_port(SOCKS_PORT)
        mode = _echo_nn(self._state.get("mode"), "tun")
        stacks_to_try = ["gvisor", "mixed", "system"] if mode == "tun" else ["system"]
        cfg_path = self._data_dir / "active_config.json"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        if self._state.get("killSwitch"):
            self._apply_killswitch_rules(str(srv.get("host") or ""))

        # اجرای WireGuard روی درایور کرنل بومی برای پینگ واقعی ICMP در CMD (بدون <1ms فیک)
        ai_route_srv = self._find_ai_routing_server(srv)
        if (not IS_MACOS) and mode == "tun" and _echo_nn(srv.get("protocol"), "").upper() == "WIREGUARD" and not self._state.get("splitApps") and not ai_route_srv:
            if self._start_native_wg(srv, dns_addr, mtu):
                self._add_direct_probe_route()
                self._set_windows_proxy(False)
                self._maybe_auto_sync_tz(srv)
                self._connected_at = time.time()
                self._state["connectionState"] = "CONNECTED"
                self._state["statusMessage"] = f"Connected • WireGuard Kernel TUN (Real Ping) • MTU {mtu}"
                threading.Thread(target=self._delayed_fetch_announcement, daemon=True).start()
                self._save_state()
                return self.get_state()

        last_err = "Core failed to start (run as Admin for TUN)"
        started = False

        local_direct_dns = self._resolve_local_direct_dns()
        if os.name == "nt":
            self._ensure_windows_firewall_rules(singbox_bin)
        if mode == "tun":
            if os.name == "nt" and not (get_app_dir() / "wintun.dll").exists():
                self._state["connectionState"] = "ERROR"
                self._state["statusMessage"] = "wintun.dll missing (check Antivirus or reinstall)"
                return self.get_state()
            self._add_direct_probe_route()

        for stack in stacks_to_try:
            cfg = build_singbox_config(
                profile=srv,
                mode=mode,
                dns_server=dns_addr,
                mtu=mtu,
                iran_split=bool(_echo_nn(self._state.get("iranSplit"), True)),
                adblock=bool(_echo_nn(self._state.get("adBlocker"), True)),
                mux_cfg=_echo_nn(self._state.get("mux"), {}),
                split_mode=_echo_nn(self._state.get("splitMode"), "bypass"),
                split_apps=_echo_nn(self._state.get("splitApps"), []),
                socks_port=self._active_port,
                tun_stack=stack,
                app_dir=str(get_app_dir()),
                ai_profile=ai_route_srv,
                local_dns=local_direct_dns,
            )
            if isinstance(cfg, dict):
                for inb in _echo_nn(cfg.get("inbounds"), []):
                    if isinstance(inb, dict) and inb.get("type") == "tun":
                        inb.pop("inet4_route_exclude_address", None)
                        if not isinstance(inb.get("route_exclude_address"), list): inb["route_exclude_address"] = []
                        excl = inb["route_exclude_address"]
                        if "1.0.0.1/32" not in excl:
                            excl.append("1.0.0.1/32")
                if isinstance(cfg.get("route"), dict):
                    if not isinstance(cfg["route"].get("rules"), list): cfg["route"]["rules"] = []
                    rules = cfg["route"]["rules"]
                    rules.insert(0, {"ip_cidr": ["1.0.0.1/32"], "outbound": "direct"})
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            if self._log_fh:
                try:
                    self._log_fh.close()
                except Exception:
                    pass
                self._log_fh = None

            if IS_MACOS and mode == "tun" and macos_support:
                pid_path = self._data_dir / "singbox_tun.pid"
                ok_mac, mac_err = macos_support.start_singbox_tun_macos(
                    str(singbox_bin), str(cfg_path), str(self._log_file), str(pid_path)
                )
                if not ok_mac:
                    last_err = mac_err or "macOS admin authorization cancelled (use System Proxy for passwordless mode)"
                    break
                time.sleep(1.3)
                alive_mac = False
                if pid_path.exists():
                    try:
                        mpid = int(pid_path.read_text(encoding="utf-8").strip())
                        try:
                            os.kill(mpid, 0)
                            alive_mac = True
                        except PermissionError:
                            alive_mac = True
                        except ProcessLookupError:
                            alive_mac = False
                    except Exception:
                        alive_mac = False
                if alive_mac:
                    self._mac_tun_active = True
                    started = True
                    break
            else:
                env = dict(os.environ)
                env["NO_COLOR"] = "1"
                try:
                    self._log_file.unlink(missing_ok=True)
                except Exception:
                    pass
                _cur_fh = open(self._log_file, "w", encoding="utf-8", errors="replace")
                self._log_fh = _cur_fh
                _cur_proc = subprocess.Popen(
                    [str(singbox_bin), "run", "-c", str(cfg_path)],
                    cwd=str(get_app_dir()),
                    stdout=_cur_fh,
                    stderr=subprocess.STDOUT,
                    creationflags=flags,
                    env=env,
                )
                self._proc = _cur_proc
                time.sleep(1.1)
                if _echo_proc_alive(_cur_proc):
                    if self._proc is _cur_proc:
                        started = True
                        break
                    try:
                        _cur_proc.terminate()
                    except Exception:
                        pass

            _fh_tmp = self._log_fh
            try:
                if _fh_tmp is not None:
                    _fh_tmp.flush()
                    _fh_tmp.close()
            except Exception:
                pass
            self._log_fh = None
            self._proc = None

            try:
                raw_log = strip_ansi(self._log_file.read_text(encoding="utf-8", errors="ignore"))
                lines = [ln.strip() for ln in raw_log.splitlines() if ln.strip()]
                if lines:
                    last_err = lines[-1]
            except Exception:
                pass

        if not started:
            self._state["connectionState"] = "ERROR"
            self._state["statusMessage"] = last_err
            return self.get_state()

        if mode == "proxy":
            self._set_windows_proxy(True)
        else:
            self._set_windows_proxy(False)

        self._maybe_auto_sync_tz(srv)
        self._connected_at = time.time()
        self._state["connectionState"] = "CONNECTED"
        mode_lbl = ("TUN (Real Ping)" if mode == "tun" else "System Proxy") + (" • Portable" if is_portable_mode() else "")
        self._state["statusMessage"] = f"Connected • {mode_lbl} • MTU {mtu}"
        threading.Thread(target=self._delayed_fetch_announcement, daemon=True).start()
        self._save_state()
        return self.get_state()

    def disconnect(self, keep_killswitch: bool = False) -> dict:
        with _echo_op_lock(self):
            self._remove_direct_probe_route()
            self._stop_native_wg()
            if IS_MACOS and macos_support and getattr(self, "_mac_tun_active", False):
                macos_support.stop_singbox_tun_macos(str(self._data_dir / "singbox_tun.pid"))
                self._mac_tun_active = False
            if not keep_killswitch:
                self._maybe_auto_restore_tz()
            _d_proc = self._proc
            self._proc = None
            if _d_proc is not None:
                try:
                    _d_proc.terminate()
                    _d_proc.wait(timeout=3)
                except Exception:
                    try:
                        _d_proc.kill()
                    except Exception:
                        pass
            if self._log_fh:
                try:
                    self._log_fh.close()
                except Exception:
                    pass
                self._log_fh = None
            self._set_windows_proxy(False)
            if not keep_killswitch and not self._state.get("killSwitch"):
                self._clear_killswitch_rules()
            self._state["connectionState"] = "DISCONNECTED"
            self._state["statusMessage"] = "Disconnected"
            return self.get_state()

    def add_subscription(self, name: str, raw_input: str) -> dict:
        raw_input = (raw_input or "").strip()
        if not raw_input:
            return self.get_state()
        if raw_input.lower().startswith(("http://", "https://")):
            item = {
                "id": str(uuid.uuid4()),
                "name": (name or "").strip() or f"Sub #{len(self._state['subscriptions']) + 1}",
                "url": raw_input,
            }
            self._state["subscriptions"].append(item)
            self._state["activeSubId"] = item["id"]
            try:
                return self._sync_sub_url(raw_input)
            except Exception as exc:
                self._state["statusMessage"] = f"Error: {exc}"
                return self.get_state()
        else:
            parsed = parse_servers(raw_input)
            self._state["servers"].extend(parsed)
            if parsed:
                self._state["activeServerId"] = parsed[0]["id"]
                self._state["statusMessage"] = f"Added {len(parsed)} config(s)"
            self._save_state()
            return self.get_state()

    def switch_subscription(self, sub_id: str) -> dict:
        target = next((s for s in self._state["subscriptions"] if s["id"] == sub_id), None)
        if not target:
            return self.get_state()
        self.disconnect()
        self._state["activeSubId"] = sub_id
        try:
            return self._sync_sub_url(target["url"])
        except Exception as exc:
            self._state["statusMessage"] = f"Sync error: {exc}"
            return self.get_state()

    def delete_subscription(self, sub_id: str) -> dict:
        self._state["subscriptions"] = [s for s in self._state["subscriptions"] if s["id"] != sub_id]
        if self._state.get("activeSubId") == sub_id:
            self.disconnect()
            next_sub = self._state["subscriptions"][0] if self._state["subscriptions"] else None
            self._state["activeSubId"] = next_sub["id"] if next_sub else None
            if next_sub:
                try:
                    return self._sync_sub_url(next_sub["url"])
                except Exception:
                    pass
            self._state["servers"] = []
            self._state["activeServerId"] = None
            self._state["subInfo"] = {"upload": 0, "download": 0, "total": 0, "expire": 0, "hasInfo": False}
        self._save_state()
        return self.get_state()

    def refresh_subscription(self) -> dict:
        sub = self._get_active_sub()
        if not sub:
            self._state["statusMessage"] = "No active subscription to update"
            return self.get_state()
        url = (sub.get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            self._state["statusMessage"] = "Manual config has no subscription URL to update"
            return self.get_state()
        try:
            return self._sync_sub_url(url)
        except Exception as exc:
            self._state["statusMessage"] = f"Refresh error: {exc}"
            return self.get_state()

    def select_server(self, srv_id: str) -> dict:
        was_conn = self._state["connectionState"] == "CONNECTED"
        self._state["activeServerId"] = srv_id
        self._save_state()
        return self.connect() if was_conn else self.get_state()


    def _real_singbox_urltest(self, servers: list[dict]) -> tuple[dict[str, int], bool]:
        """Measure real end-to-end HTTP 204 latency via temporary sing-box HTTP proxy."""
        from concurrent.futures import ThreadPoolExecutor
        singbox_name = "sing-box" if IS_MACOS else "sing-box.exe"
        singbox_bin = get_app_dir() / singbox_name
        if not singbox_bin.exists() or not servers:
            return {}, False
    
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        local_direct_dns = "8.8.8.8"
        try:
            local_direct_dns = self._resolve_local_direct_dns() or "8.8.8.8"
        except Exception:
            pass
    
        def _alloc_ports(count: int) -> list[int]:
            ports = []
            socks_hold = []
            try:
                for _ in range(count):
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                        try:
                            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                        except Exception:
                            pass
                    s.bind(("127.0.0.1", 0))
                    ports.append(int(s.getsockname()[1]))
                    socks_hold.append(s)
            finally:
                for s in socks_hold:
                    try:
                        s.close()
                    except Exception:
                        pass
            return ports
    
        def _http204_over_proxy(port: int, timeout_s: float = 3.2) -> int:
            s = None
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout_s)
                t0 = time.perf_counter()
                s.connect(("127.0.0.1", port))
                req = (
                    b"GET http://cp.cloudflare.com/generate_204 HTTP/1.1\r\n"
                    b"Host: cp.cloudflare.com\r\n"
                    b"User-Agent: EcholicensePing/2.1\r\n"
                    b"Connection: close\r\n\r\n"
                )
                s.sendall(req)
                resp = s.recv(64)
                dt = int((time.perf_counter() - t0) * 1000)
                if not resp or not resp.startswith(b"HTTP/"):
                    return -1
                first_line = resp.split(b"\r\n", 1)[0]
                parts = first_line.split(b" ")
                code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
                if code in (200, 204, 301, 302, 403):
                    return max(1, dt)
                return -1
            except Exception:
                return -1
            finally:
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass
    
        def _run_batch(batch_items: list[tuple[str, dict, dict]]) -> tuple[dict[str, int], bool]:
            if not batch_items:
                return {}, False
            ports = _alloc_ports(len(batch_items))
            if len(ports) != len(batch_items):
                return {}, False
            try:
                base_cfg = build_singbox_config(
                    profile=batch_items[0][1],
                    mode="proxy",
                    dns_server="1.1.1.1",
                    mtu=1360,
                    iran_split=False,
                    adblock=False,
                    mux_cfg={"enabled": False},
                    split_mode="bypass",
                    split_apps=[],
                    socks_port=ports[0],
                    tun_stack="system",
                    app_dir=str(get_app_dir()),
                    ai_profile=None,
                    local_dns=local_direct_dns,
                )
            except Exception:
                return {}, False
    
            inbounds = []
            outbounds = []
            rules = []
            port_map = {}
            for idx, (sid, _srv, ob) in enumerate(batch_items):
                in_tag = f"pin-{idx}"
                out_tag = f"pout-{idx}"
                ob_copy = dict(ob)
                ob_copy["tag"] = out_tag
                inbounds.append({
                    "type": "http",
                    "tag": in_tag,
                    "listen": "127.0.0.1",
                    "listen_port": ports[idx],
                })
                outbounds.append(ob_copy)
                rules.append({"inbound": [in_tag], "outbound": out_tag})
                port_map[sid] = ports[idx]
    
            existing_tags = set()
            for ob in (base_cfg.get("outbounds") or []):
                if isinstance(ob, dict) and ob.get("tag") in ("direct", "block", "dns-out"):
                    outbounds.append(ob)
                    existing_tags.add(ob.get("tag"))
            if "direct" not in existing_tags:
                outbounds.append({"type": "direct", "tag": "direct"})
    
            route_cfg = dict(base_cfg.get("route") or {})
            kept_rules = [
                r for r in (route_cfg.get("rules") or [])
                if isinstance(r, dict) and (r.get("protocol") == "dns" or r.get("action") == "hijack-dns" or r.get("outbound") == "dns-out")
            ]
            route_cfg["rules"] = kept_rules + rules
            route_cfg["final"] = "direct"
            route_cfg["auto_detect_interface"] = True
    
            probe_cfg = {
                "log": {"level": "error"},
                "dns": base_cfg.get("dns"),
                "inbounds": inbounds,
                "outbounds": outbounds,
                "route": route_cfg,
            }
            if not probe_cfg["dns"]:
                probe_cfg.pop("dns", None)
    
            cfg_file = self._data_dir / f"ping_probe_{os.getpid()}_{int(time.time() * 1000)}.json"
            proc = None
            try:
                cfg_file.write_text(json.dumps(probe_cfg), encoding="utf-8")
                chk = subprocess.run(
                    [str(singbox_bin), "check", "-c", str(cfg_file)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    timeout=4,
                )
                if chk.returncode != 0:
                    return {}, False
                proc = subprocess.Popen(
                    [str(singbox_bin), "run", "-c", str(cfg_file)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
                ready = False
                for _ in range(18):
                    if proc.poll() is not None:
                        break
                    ts = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    ts.settimeout(0.12)
                    try:
                        ts.connect(("127.0.0.1", ports[0]))
                        ready = True
                        break
                    except Exception:
                        time.sleep(0.08)
                    finally:
                        try:
                            ts.close()
                        except Exception:
                            pass
                if not ready or proc.poll() is not None:
                    return {}, False
    
                res = {}
                with ThreadPoolExecutor(max_workers=min(12, len(port_map))) as ex:
                    futs = {sid: ex.submit(_http204_over_proxy, p) for sid, p in port_map.items()}
                    for sid, fut in futs.items():
                        try:
                            res[sid] = fut.result()
                        except Exception:
                            res[sid] = -1
                return res, True
            except Exception:
                return {}, False
            finally:
                if proc is not None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                try:
                    cfg_file.unlink(missing_ok=True)
                except Exception:
                    pass
    
        valid_items = []
        for idx, srv in enumerate(servers):
            if not isinstance(srv, dict):
                continue
            sid = str(srv.get("id") or f"idx-{idx}")
            try:
                ob = build_outbound(srv, 1360, {"enabled": False})
                if isinstance(ob, dict) and ob.get("type"):
                    valid_items.append((sid, srv, ob))
            except Exception:
                pass
    
        results: dict[str, int] = {}
        any_ok = False
        batch_size = 12
        for start in range(0, len(valid_items), batch_size):
            chunk = valid_items[start : start + batch_size]
            r_map, ok = _run_batch(chunk)
            if ok:
                results.update(r_map)
                any_ok = True
            elif len(chunk) > 1:
                for single in chunk:
                    r1, ok1 = _run_batch([single])
                    if ok1:
                        results.update(r1)
                        any_ok = True
        return results, any_ok

    def ping_all(self) -> dict:
        if self._state.get("connectionState") != "CONNECTED":
            self._capture_physical_interface()

        use_phys_bind = (
            os.name == "nt"
            and self._state.get("connectionState") == "CONNECTED"
            and self._state.get("mode") == "tun"
            and not getattr(self, "_native_wg_active", False)
            and bool(self._phys_if_index)
            and bool(self._phys_ip)
        )

        def _tcp_connect_ms(ip: str, port: int, family: int, bind_phys: bool) -> int:
            sock = None
            try:
                sock = socket.socket(family, socket.SOCK_STREAM)
                sock.settimeout(1.8)
                if bind_phys and family == socket.AF_INET:
                    # IP_UNICAST_IF (31) در ویندوز با ترتیب بایت شبکه باعث دور زدن کامل EcholicenseTUN می‌شود
                    sock.setsockopt(socket.IPPROTO_IP, 31, struct.pack("!I", self._phys_if_index))
                    sock.bind((self._phys_ip, 0))
                t0 = time.perf_counter()
                sock.connect((ip, port))
                return max(1, int((time.perf_counter() - t0) * 1000))
            except Exception:
                return -1
            finally:
                if sock:
                    try:
                        sock.close()
                    except Exception:
                        pass

        _real_map, _real_ok = self._real_singbox_urltest(self._state.get('servers') or [])

        def _ping_one(srv: dict) -> dict:
            item = dict(srv)
            _sid = str(item.get("id") or "")
            if _real_ok and _sid in _real_map:
                item["pingMs"] = _real_map[_sid]
                return item
            host = (item.get("host") or "").strip()
            port = int(item.get("port") or 443)
            if not host:
                item["pingMs"] = -1
                return item

            family = socket.AF_INET
            try:
                infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
                target_ip = infos[0][4][0]
            except Exception:
                try:
                    infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
                    family = infos[0][0]
                    target_ip = infos[0][4][0]
                except Exception:
                    item["pingMs"] = -1
                    return item

            if str(target_ip).startswith(("198.18.", "198.19.", "127.")):
                item["pingMs"] = -1
            else:
                item["pingMs"] = _tcp_connect_ms(target_ip, port, family, use_phys_bind)
            return item

        with ThreadPoolExecutor(max_workers=12) as ex:
            results = list(ex.map(_ping_one, list(self._state["servers"])))
        results.sort(key=lambda x: x["pingMs"] if x["pingMs"] > 0 else 999999)
        self._state["servers"] = results
        fastest = next((x["pingMs"] for x in results if x["pingMs"] > 0), None)
        self._state["statusMessage"] = f"Ping done • Fastest: {fastest}ms" if fastest else "Ping completed"
        self._save_state()
        return self.get_state()


    def set_mode(self, mode: str) -> dict:
        was_conn = self._state["connectionState"] == "CONNECTED"
        self._state["mode"] = "proxy" if mode == "proxy" else "tun"
        self._save_state()
        return self.connect() if was_conn else self.get_state()

    def toggle_ai_pro(self) -> dict:
        next_val = not bool(self._state.get("aiProOnly"))
        if next_val:
            ai_list = [s for s in self._state["servers"] if s.get("isAiPro")]
            if not ai_list:
                self._state["statusMessage"] = "No AI Pro server found"
                return self.get_state()
            self._state["aiProOnly"] = True
            self._state["gamingOnly"] = False
            self._state["activeServerId"] = ai_list[0]["id"]
            self._save_state()
            return self.connect()
        self._state["aiProOnly"] = False
        self._save_state()
        return self.get_state()

    def toggle_gaming(self) -> dict:
        next_val = not bool(self._state.get("gamingOnly"))
        if next_val:
            g_list = [s for s in self._state["servers"] if s.get("isGaming")]
            if not g_list:
                g_list = [s for s in self._state["servers"] if s.get("protocol") == "WIREGUARD"]
            if not g_list:
                self._state["statusMessage"] = "No Gaming WireGuard config found"
                return self.get_state()
            self._state["gamingOnly"] = True
            self._state["aiProOnly"] = False
            self._state["mode"] = "tun"
            self._state["activeServerId"] = g_list[0]["id"]
            self._save_state()
            return self.connect()
        self._state["gamingOnly"] = False
        self._save_state()
        return self.get_state()

    def toggle_killswitch(self, enabled: bool) -> dict:
        self._state["killSwitch"] = bool(enabled)
        if not enabled:
            self._clear_killswitch_rules()
        elif self._state["connectionState"] == "CONNECTED":
            srv = self._get_active_server()
            if srv:
                self._apply_killswitch_rules(srv["host"])
        self._save_state()
        return self.get_state()

    def update_settings(self, patch: dict) -> dict:
        if "startupApp" in patch:
            self._apply_startup_registry(bool(patch["startupApp"]))
        self._state.update(patch)
        self._save_state()
        if self._state["connectionState"] == "CONNECTED" and any(
            k in patch for k in ("iranSplit", "adBlocker", "mtu", "autoMtu", "manualDns", "mux", "splitMode", "splitApps", "smartAiRouting")
        ):
            return self.connect()
        return self.get_state()

    def get_running_apps(self) -> list[str]:
        if IS_MACOS and macos_support:
            return macos_support.list_installed_and_running_apps()
        ignore = {"svchost.exe", "system", "registry", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe", "sing-box.exe", "echolicensevpn.exe"}
        found = set()
        for p in psutil.process_iter(["name"]):
            try:
                name = (p.info.get("name") or "").strip()
                if (name.lower().endswith(".exe") and (("portable" in name.lower()) if is_portable_mode() else ("portable" not in name.lower()))) and name.lower() not in ignore:
                    found.add(name)
            except Exception:
                continue
        for preset in ["chrome.exe", "msedge.exe", "firefox.exe", "Telegram.exe", "Discord.exe", "steam.exe", "cs2.exe", "VALORANT-Win64-Shipping.exe", "bf6.exe"]:
            found.add(preset)
        return sorted(found, key=str.lower)

    def browse_exe_for_split(self) -> dict:
        if not self._window:
            return self.get_state()
        result = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("Applications (*.exe)",))
        if result:
            exe_name = Path(result[0]).name
            apps = list(_echo_nn(self._state.get("splitApps"), []))
            if exe_name not in apps:
                apps.append(exe_name)
                self._state["splitApps"] = apps
                self._save_state()
        return self.get_state()

    def dismiss_announcement(self, aid: int) -> dict:
        self._state["dismissedAnnouncementId"] = int(aid)
        self._state["announcement"] = None
        self._save_state()
        return self.get_state()

    def get_logs(self) -> str:
        try:
            if self._log_file.exists():
                return strip_ansi(self._log_file.read_text(encoding="utf-8", errors="ignore")) or "No logs yet."
        except Exception as exc:
            return f"Failed to read logs: {exc}"
        return "No logs yet."




    def _build_tray_image(self, conn_state: str, gaming: bool):
        if Image is None:
            return None
        icon_path = get_resource_dir() / "assets" / "icon.png"
        if icon_path.exists():
            img = Image.open(icon_path).convert("RGBA").resize((64, 64), Image.LANCZOS)
        else:
            img = Image.new("RGBA", (64, 64), (17, 25, 31, 255))
            d = ImageDraw.Draw(img)
            d.ellipse((8, 8, 56, 56), outline=(34, 228, 255, 255), width=5)

        if conn_state == "CONNECTED":
            dot_color = (255, 90, 110, 255) if gaming else (0, 229, 163, 255)
            d = ImageDraw.Draw(img)
            d.ellipse((40, 40, 62, 62), fill=(10, 16, 22, 255))
            d.ellipse((43, 43, 59, 59), fill=dot_color)
        elif conn_state == "ERROR":
            d = ImageDraw.Draw(img)
            d.ellipse((40, 40, 62, 62), fill=(10, 16, 22, 255))
            d.ellipse((43, 43, 59, 59), fill=(255, 176, 32, 255))
        return img

    def _sync_tray(self):
        if self._tray is None:
            return
        sig = (
            self._state.get("connectionState"),
            bool(self._state.get("gamingOnly")),
            self._state.get("mode"),
        )
        if sig == self._last_tray_sig:
            return
        self._last_tray_sig = sig
        try:
            img = self._build_tray_image(sig[0], sig[1])
            if img is not None:
                self._tray.icon = img
            status_lbl = "Connected" if sig[0] == "CONNECTED" else "Disconnected"
            mode_lbl = "TUN" if sig[2] == "tun" else "Proxy"
            self._tray.title = f"Echolicense VPN ({status_lbl} • {mode_lbl})"
            self._tray.update_menu()
        except Exception:
            pass

    def show_window(self, *_args):
        if self._window is not None:
            try:
                self._window.show()
                self._window.restore()
            except Exception:
                pass

    def quit_app(self, *_args):
        self._quitting = True
        try:
            self.disconnect()
            self._clear_killswitch_rules()
        except Exception:
            pass
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
        os._exit(0)

    def start_tray(self):
        if IS_MACOS or pystray is None or self._tray is not None:
            return
        try:
            img = self._build_tray_image(self._state.get("connectionState"), bool(self._state.get("gamingOnly")))
            menu = pystray.Menu(
                pystray.MenuItem("Open Echolicense", lambda icon, item: self.show_window(), default=True),
                pystray.MenuItem(
                    lambda item: "Disconnect" if self._state.get("connectionState") == "CONNECTED" else "Connect",
                    lambda icon, item: threading.Thread(target=self.toggle_connect, daemon=True).start(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "TUN Mode (Real Ping)",
                    lambda icon, item: threading.Thread(target=self.set_mode, args=("tun",), daemon=True).start(),
                    checked=lambda item: self._state.get("mode") == "tun",
                ),
                pystray.MenuItem(
                    "System Proxy",
                    lambda icon, item: threading.Thread(target=self.set_mode, args=("proxy",), daemon=True).start(),
                    checked=lambda item: self._state.get("mode") == "proxy",
                ),
                pystray.MenuItem(
                    "Gaming Mode (WireGuard)",
                    lambda icon, item: threading.Thread(target=self.toggle_gaming, daemon=True).start(),
                    checked=lambda item: bool(self._state.get("gamingOnly")),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Exit", lambda icon, item: threading.Thread(target=self.quit_app, daemon=True).start()),
            )
            self._tray = pystray.Icon(APP_NAME, img, f"Echolicense VPN v{APP_VERSION}", menu)
            self._tray.run_detached()
        except Exception:
            self._tray = None

    def minimize_window(self):
        if self._window is not None:
            try:
                self._window.minimize()
            except Exception:
                pass

    def close_window(self):
        if self._tray is not None and self._window is not None:
            try:
                self._window.hide()
                return
            except Exception:
                pass
        threading.Thread(target=self.quit_app, daemon=True).start()

    def _ensure_deeplink_protocol(self):
        if os.name != "nt" or not getattr(sys, "frozen", False):
            return
        try:
            import winreg
            exe = sys.executable
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\echolicense") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Echolicense Protocol")
                winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\echolicense\shell\open\command") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{exe}" "%1"')
        except Exception:
            pass

    def handle_deeplink(self, uri: str) -> dict:
        from urllib.parse import urlparse, parse_qs, unquote
        try:
            u = urlparse((uri or "").strip())
            if ((u.scheme) or '').lower() != "echolicense":
                return self.get_state()
            qs = parse_qs(u.query)
            raw = (qs.get("url") or qs.get("sub") or qs.get("config") or [""])[0]
            if not raw and u.fragment and ("://" in u.fragment):
                raw = u.fragment
            raw = unquote(raw).strip()
            name = unquote((qs.get("name") or ["Telegram Plan"])[0]).strip() or "Telegram Plan"
            if raw:
                self.add_subscription(name, raw)
                self._show_windows_toast("Echolicense VPN", f"Subscription imported: {name}")
                self.show_window()
        except Exception:
            pass
        return self.get_state()

    def _poll_pending_deeplink(self):
        import tempfile
        f = Path(tempfile.gettempdir()) / "echolicense_pending_deeplink.txt"
        if f.exists():
            try:
                uri = f.read_text(encoding="utf-8").strip()
                f.unlink(missing_ok=True)
                if uri:
                    self.handle_deeplink(uri)
            except Exception:
                pass

    def _check_traffic_alert(self):
        try:
            from datetime import date
            info = self._state.get("subInfo") or {}
            if not info.get("hasInfo"):
                return
            today = date.today().isoformat()
            if self._state.get("lastTrafficAlertDate") == today:
                return
            total = int(info.get("total") or 0)
            used = int(info.get("upload") or 0) + int(info.get("download") or 0)
            expire = int(info.get("expire") or 0)
            low_gb = total > 0 and ((total - used) < 5 * 1024**3 or (total - used) / max(1, total) < 0.10)
            rem_days = None
            if expire > 0:
                diff = expire - int(time.time())
                rem_days = 0 if diff <= 0 else (diff // 86400) + 1
            low_days = rem_days is not None and rem_days <= 3
            if low_gb or low_days:
                self._state["lastTrafficAlertDate"] = today
                self._save_state()
                parts = []
                if low_gb:
                    rem_g = max(0.0, (total - used) / (1024**3))
                    parts.append(f"{rem_g:.1f} GB left")
                if low_days:
                    parts.append(f"{rem_days} day(s) left")
                self._show_windows_toast(
                    "Echolicense Subscription Reminder",
                    " • ".join(parts) + " — Renew in @echopress_bot",
                )
        except Exception:
            pass

    @staticmethod
    def _is_ai_server(srv: dict) -> bool:
        nm = (srv.get("name") or "").lower()
        return any(k in nm for k in ("ai pro", "aipro", "ai-pro", "ai_pro")) or bool(re.search(r"(^|[\s\-_\[\]()|])ai([\s\-_\[\]()|]|$)", nm))

    @staticmethod
    def _is_game_server(srv: dict) -> bool:
        nm = (srv.get("name") or "").lower()
        return _echo_nn(srv.get("protocol"), "").upper() == "WIREGUARD" and any(k in nm for k in ("gaming", "game", "گیم"))

    def _find_ai_routing_server(self, active_srv: dict):
        if not _echo_nn(self._state.get("smartAiRouting"), False):
            return None
        if self._is_ai_server(active_srv):
            return None

        us_re = re.compile(r"(^|[\s\-_\[\]()|•·.,/])(us|usa)([\s\-_\[\]()|•·.,/\d]|$)", re.I)
        ir_re = re.compile(r"(^|[\s\-_\[\]()|•·.,/])(ir|iran|ایران)([\s\-_\[\]()|•·.,/\d]|$)", re.I)
        ru_re = re.compile(r"(^|[\s\-_\[\]()|•·.,/])(ru|russia|روسیه)([\s\-_\[\]()|•·.,/\d]|$)", re.I)

        def is_iran(name: str) -> bool:
            return ("🇮🇷" in name) or ("ایران" in name) or bool(ir_re.search(name))

        def is_us(name: str) -> bool:
            low = name.lower()
            return (
                ("🇺🇸" in name)
                or any(k in low for k in ("united states", "america", "آمریکا", "امریکا", "amazon", "aws"))
                or bool(us_re.search(low))
            )

        cands = [c for c in (self._state.get("servers") or []) if isinstance(c, dict) and c.get("id") != active_srv.get("id")]
        for cand in cands:
            if self._is_ai_server(cand):
                return cand
        for cand in cands:
            if is_us(cand.get("name") or ""):
                return cand
        if is_iran(active_srv.get("name") or ""):
            for cand in cands:
                nm = cand.get("name") or ""
                if not is_iran(nm) and not ru_re.search(nm) and ("🇷🇺" not in nm):
                    return cand
        return None

    def _pick_failover_server(self):
        srvs = self._state.get("servers") or []
        act_id = self._state.get("activeServerId")
        if self._state.get("gamingOnly"):
            pool = [s for s in srvs if self._is_game_server(s)] or srvs
        elif self._state.get("aiProOnly"):
            pool = [s for s in srvs if self._is_ai_server(s)] or srvs
        else:
            pool = srvs
        pool = [s for s in pool if s.get("id") != act_id]
        if not pool:
            return None
        good = [s for s in pool if isinstance(s.get("pingMs"), int) and s["pingMs"] > 0]
        if good:
            good.sort(key=lambda x: x["pingMs"])
            return good[0]
        return pool[0]

    def _win_tz_backup_file(self) -> Path:
        return self._data_dir / "tz_backup.json"

    def _win_get_timezone(self) -> str:
        if os.name != "nt":
            return ""
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = subprocess.check_output(["tzutil", "/g"], text=True, timeout=5, creationflags=flags)
            return out.strip() or "Unknown"
        except Exception:
            return "Unknown"

    def _win_expected_timezone(self, server_name: str, smart_ai_enabled: bool = False) -> str:
        low = (server_name or "").lower()
        for pattern, tz_id in WIN_TIMEZONE_MAP:
            if re.search(pattern, low, re.I):
                return tz_id
        return "Eastern Standard Time"

    def _win_load_tz_backup(self) -> str:
        try:
            bf = self._win_tz_backup_file()
            if bf.exists():
                return str(json.loads(bf.read_text(encoding="utf-8")).get("original_timezone") or "")
        except Exception:
            pass
        return ""

    def _win_save_tz_backup(self, tz_id: str) -> None:
        try:
            bf = self._win_tz_backup_file()
            bf.parent.mkdir(parents=True, exist_ok=True)
            bf.write_text(json.dumps({"original_timezone": tz_id}), encoding="utf-8")
        except Exception:
            pass

    def _win_sync_timezone(self, server_name: str, smart_ai_enabled: bool = False) -> dict:
        if os.name != "nt":
            return {"ok": False, "error": "Windows only"}
        cur_tz = self._win_get_timezone()
        target_tz = self._win_expected_timezone(server_name, smart_ai_enabled)
        if cur_tz == target_tz:
            return {"ok": True, "timezone": target_tz, "changed": False}
        if not self._win_load_tz_backup() and cur_tz and cur_tz != "Unknown":
            self._win_save_tz_backup(cur_tz)
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(
                ["tzutil", "/s", target_tz],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=flags,
            )
            ok = res.returncode == 0
            err = "" if ok else ((res.stderr or res.stdout or "Run as Administrator").strip())
            return {"ok": ok, "timezone": target_tz if ok else cur_tz, "error": err}
        except Exception as exc:
            return {"ok": False, "timezone": cur_tz, "error": str(exc)}

    def _win_restore_timezone(self) -> dict:
        if os.name != "nt":
            return {"ok": False, "error": "Windows only"}
        orig = self._win_load_tz_backup()
        if not orig:
            return {"ok": True, "restored": False, "timezone": self._win_get_timezone()}
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(
                ["tzutil", "/s", orig],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=flags,
            )
            ok = res.returncode == 0
            if ok:
                try:
                    self._win_tz_backup_file().unlink(missing_ok=True)
                except Exception:
                    pass
            err = "" if ok else ((res.stderr or res.stdout or "Failed to restore timezone").strip())
            return {"ok": ok, "restored": ok, "timezone": orig if ok else self._win_get_timezone(), "error": err}
        except Exception as exc:
            return {"ok": False, "restored": False, "timezone": self._win_get_timezone(), "error": str(exc)}

    def _win_open_location_settings(self) -> bool:
        if os.name != "nt":
            return False
        try:
            os.startfile("ms-settings:privacy-location")
            return True
        except Exception:
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:privacy-location"], creationflags=flags)
                return True
            except Exception:
                return False

    def _maybe_auto_sync_tz(self, srv: dict) -> None:
        if not self._state.get("autoTzSync"):
            return
        if not (self._is_ai_server(srv) or self._state.get("smartAiRouting")):
            return
        srv_name = _echo_nn(srv.get("name"), "")
        smart_ai = bool(self._state.get("smartAiRouting"))
        if IS_MACOS and macos_support:
            threading.Thread(
                target=macos_support.sync_timezone_for_server,
                args=(srv_name, smart_ai),
                daemon=True,
            ).start()
        elif os.name == "nt":
            threading.Thread(
                target=self._win_sync_timezone,
                args=(srv_name, smart_ai),
                daemon=True,
            ).start()

    def _maybe_auto_restore_tz(self) -> None:
        if not self._state.get("autoTzSync"):
            return
        if IS_MACOS and macos_support:
            threading.Thread(target=macos_support.restore_original_timezone, daemon=True).start()
        elif os.name == "nt":
            threading.Thread(target=self._win_restore_timezone, daemon=True).start()

    def get_privacy_guard(self) -> dict:
        srv = self._get_active_server() or {}
        is_conn = self._state.get("connectionState") == "CONNECTED"
        smart_ai = bool(_echo_nn(self._state.get("smartAiRouting"), False))
        if IS_MACOS and macos_support:
            st = macos_support.get_privacy_guard_status(_echo_nn(srv.get("name"), ""), is_conn, smart_ai)
            st["platform"] = "macos"
            st["autoTzSync"] = bool(_echo_nn(self._state.get("autoTzSync"), False))
            return st
        if os.name == "nt":
            sys_tz = self._win_get_timezone()
            rec_tz = self._win_expected_timezone(_echo_nn(srv.get("name"), ""), smart_ai)
            orig_tz = self._win_load_tz_backup()
            low_tz = sys_tz.lower()
            is_iran_tz = ("iran" in low_tz) or ("tehran" in low_tz)
            mismatch = bool(is_conn and (is_iran_tz or (sys_tz and sys_tz != "Unknown" and sys_tz != rec_tz)))
            return {
                "supported": True,
                "platform": "windows",
                "systemTimezone": sys_tz,
                "recommendedTimezone": rec_tz,
                "timezoneMismatch": mismatch,
                "timezoneOverridden": bool(orig_tz),
                "originalTimezone": orig_tz,
                "quicGuard": True,
                "dnsLeakGuard": True,
                "autoTzSync": bool(_echo_nn(self._state.get("autoTzSync"), False)),
            }
        return {"supported": False}

    def sync_macos_timezone(self) -> dict:
        srv = self._get_active_server() or {}
        smart_ai = bool(_echo_nn(self._state.get("smartAiRouting"), False))
        if IS_MACOS and macos_support:
            res = macos_support.sync_timezone_for_server(_echo_nn(srv.get("name"), ""), smart_ai)
        elif os.name == "nt":
            res = self._win_sync_timezone(_echo_nn(srv.get("name"), ""), smart_ai)
        else:
            return {"ok": False, "error": "Unsupported platform"}
        res["guard"] = self.get_privacy_guard()
        return res

    def restore_macos_timezone(self) -> dict:
        if IS_MACOS and macos_support:
            res = macos_support.restore_original_timezone()
        elif os.name == "nt":
            res = self._win_restore_timezone()
        else:
            return {"ok": False, "error": "Unsupported platform"}
        res["guard"] = self.get_privacy_guard()
        return res

    def open_macos_location_settings(self) -> dict:
        if IS_MACOS and macos_support:
            return {"ok": macos_support.open_macos_location_settings()}
        if os.name == "nt":
            return {"ok": self._win_open_location_settings()}
        return {"ok": False}

    def open_url(self, url: str):
        webbrowser.open(url)


def main():
    import tempfile
    deeplink_arg = next((a for a in sys.argv[1:] if a.lower().startswith("echolicense://")), None)
    _instance_mutex = None
    if os.name == "nt":
        try:
            import ctypes
            _instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\EcholicenseVPN_SingleInstance_v2")
            if ctypes.windll.kernel32.GetLastError() == 183:
                if deeplink_arg:
                    (Path(tempfile.gettempdir()) / "echolicense_pending_deeplink.txt").write_text(deeplink_arg, encoding="utf-8")
                return
        except Exception:
            pass

    api = EcholicenseApi()
    if IS_MACOS and macos_support:
        macos_support.register_url_handler(lambda uri: threading.Thread(target=api.handle_deeplink, args=(uri,), daemon=True).start())
    if deeplink_arg:
        threading.Timer(1.2, api.handle_deeplink, args=(deeplink_arg,)).start()
    index_html = str(get_resource_dir() / "ui" / "index.html")
    win = webview.create_window(
        title="Echolicense VPN v2.1.7",
        url=index_html,
        js_api=api,
        width=445,
        height=780,
        resizable=False,
        frameless=True,
        easy_drag=False,
        background_color="#0A1016",
    )
    api._window = win

    def on_closing():
        if not api._quitting and api._tray is not None:
            try:
                win.hide()
                return False
            except Exception:
                pass
        return True

    win.events.closing += on_closing
    webview.start(api.start_tray, debug=False)


if __name__ == "__main__":
    main()
