"""OS-level control: local machine automation, Android phone control via
ADB, and remote-node control (a paired PC/phone agent).

This is the layer that lets JARVIS act on the machine it lives on — launch
apps, manage windows, type and click — and on Sir's phone over ADB, or on
any paired node running ``node_agent.py``. It is built brakes-first:

- Every capability is *detected*, never assumed. Missing libraries, no
  display, no ``adb`` binary, no paired device: each fails plainly with the
  exact install/pairing step (see ``docs/OS_CONTROL.md``).
- JARVIS-side, every consequential action is an approval-gated L3 tool
  (``tools.py``), classified by ``governance.py`` and stoppable by the
  safety plane (safe mode / emergency stop refuse them).
- The node agent trusts its token: the token *is* the authority. It binds
  to localhost by default; LAN binding is for trusted networks/VPN only.

Nothing here stores secrets: screenshots land in ``data/screenshots/`` on
the controlling machine; typed text passes the same sensitive-content gate
as chat input before it is logged or persisted anywhere.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import platform
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class OSControlError(Exception):
    pass


INSTALL_HINT = "See docs/OS_CONTROL.md — run: python scripts/setup_os_control.py --install"
ADB_HINT = ("Automatic: python scripts/setup_os_control.py --install downloads "
            "Android platform-tools (adb) for you. Manual alternative: "
            "https://developer.android.com/tools/adb — then pair the phone "
            "(USB debugging or Wireless debugging). " + INSTALL_HINT)

_TOOLS_DIR = Path(__file__).parent / "tools" / "platform-tools"


def _platform_tools_url() -> str:
    if sys.platform.startswith("win"):
        flavour = "windows"
    elif sys.platform == "darwin":
        flavour = "darwin"
    else:
        flavour = "linux"
    return f"https://dl.google.com/android/repository/platform-tools-latest-{flavour}.zip"


def _bundled_adb() -> Path | None:
    candidate = _TOOLS_DIR / ("adb.exe" if sys.platform.startswith("win") else "adb")
    return candidate if candidate.exists() else None


def _find_adb() -> str | None:
    bundled = _bundled_adb()
    if bundled is not None:
        return str(bundled)
    return shutil.which("adb")


def ensure_platform_tools(download: bool = True, timeout: float = 180.0) -> dict[str, Any]:
    """Return the adb binary path, downloading official platform-tools into
    ``tools/platform-tools/`` when missing (the automatic path Sir asked
    for). PATH-installed adb is used as-is; nothing is downloaded twice.
    Plain failures carry the manual steps."""
    bundled = _bundled_adb()
    if bundled is not None:
        return {"adb_path": str(bundled), "source": "bundled (tools/platform-tools)",
                "url": _platform_tools_url()}
    on_path = shutil.which("adb")
    if on_path:
        return {"adb_path": on_path, "source": "PATH", "url": _platform_tools_url()}
    url = _platform_tools_url()
    if not download:
        raise OSControlError(
            f"adb is not installed (no bundled copy, not on PATH). Automatic install: "
            f"python scripts/setup_os_control.py --install (downloads {url}). "
            "Manual: download the zip, unzip, put the folder on PATH.")
    import zipfile

    _TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    archive = _TOOLS_DIR.parent / "platform-tools-download.zip"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp, \
                open(archive, "wb") as fh:
            shutil.copyfileobj(resp, fh, length=1024 * 256)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OSControlError(
            f"Automatic platform-tools download failed ({exc.__class__.__name__}) from {url}. "
            "Check the network, then re-run — or install manually: download the zip, "
            "unzip it, and put the platform-tools folder on PATH "
            "(full steps: docs/OS_CONTROL.md#phone).") from exc
    try:
        with zipfile.ZipFile(archive) as zf:
            # The official zip contains a top-level platform-tools/ folder;
            # extract into tools/ so it lands at tools/platform-tools/adb.
            dest_root = _TOOLS_DIR.parent.resolve()
            for member in zf.infolist():
                target = (dest_root / member.filename).resolve()
                if not str(target).startswith(str(dest_root)):
                    raise OSControlError("Refusing unsafe path inside platform-tools archive.")
                zf.extract(member, dest_root)
    except zipfile.BadZipFile as exc:
        raise OSControlError("Downloaded platform-tools archive was corrupt — "
                             "delete tools/platform-tools-download.zip and retry.") from exc
    finally:
        try:
            archive.unlink(missing_ok=True)
        except OSError:
            pass
    installed = _bundled_adb()
    if installed is None:
        raise OSControlError("platform-tools downloaded but no adb binary appeared "
                             f"under {_TOOLS_DIR} — manual install: {url}")
    if not sys.platform.startswith("win"):
        try:
            installed.chmod(0o755)
        except OSError:
            pass
    return {"adb_path": str(installed), "source": "auto-downloaded official platform-tools",
            "url": url}

NODE_ACTIONS = ("system_info", "list_processes", "window_list", "launch_app",
                "focus_window", "type_text", "press_keys", "click",
                "screenshot", "open_url")


# ---- Capability detection (honest states, never assumed) ----

def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def _display_present() -> bool:
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _package_hint(module: str, pip_name: str) -> dict[str, Any]:
    present = _has(module)
    return {"available": present, "module": module, "pip": pip_name,
            "detail": "installed" if present else f"not installed — pip install {pip_name}"}


def capabilities() -> dict[str, Any]:
    adb_path = _find_adb()
    node_url, _token, node_source = _node_config()
    display = _display_present()
    gui_ready = _has("pyautogui") and display
    local = {
        "processes": _package_hint("psutil", "psutil"),
        "gui_automation": {**_package_hint("pyautogui", "PyAutoGUI"),
                           "display_present": display,
                           "available": gui_ready,
                           "detail": ("ready" if gui_ready else
                                      "not ready — needs PyAutoGUI and a graphical display")},
        "window_management": _package_hint("pygetwindow", "pygetwindow"),
        "keyboard_input": _package_hint("pynput", "pynput"),
        "imaging": _package_hint("PIL", "Pillow"),
    }
    verdicts = []
    verdicts.append("Local process/system queries: "
                    + ("ready" if local["processes"]["available"] else "unavailable (install psutil)"))
    verdicts.append("Local GUI control (windows, typing, clicking): "
                    + ("ready" if gui_ready else "not installed — " + INSTALL_HINT))
    verdicts.append("Phone control (ADB): "
                    + (f"adb found at {adb_path}" if adb_path else "adb not found — " + ADB_HINT))
    verdicts.append("Remote node: "
                    + (f"configured via {node_source} ({node_url})" if node_url
                       else "not paired — run node_agent.py on the device and set JARVIS_NODE_URL/TOKEN"))
    return {
        "platform": {"system": platform.system(), "release": platform.release(),
                     "machine": platform.machine(), "python": sys.version.split()[0]},
        "local": local,
        "phone_adb": {"available": bool(adb_path), "adb_path": adb_path,
                      "detail": "ready" if adb_path else ADB_HINT},
        "node": {"configured": bool(node_url), "url": node_url, "source": node_source},
        "verdicts": verdicts,
        "rule": "Capabilities are detected live on this machine. A missing "
                "capability fails plainly with its install step — JARVIS "
                "never pretends to control a machine it cannot reach.",
    }


def _require(module: str, pip_name: str):
    if not _has(module):
        raise OSControlError(
            f"{module} is not installed on this machine. Run: pip install {pip_name}. {INSTALL_HINT}")
    return __import__(module)


def _require_gui(module: str, pip_name: str):
    if not _display_present():
        raise OSControlError(
            "No graphical display detected (DISPLAY/WAYLAND_DISPLAY unset). "
            "GUI automation needs a desktop session — run this on Sir's "
            "desktop machine, or under xvfb on a headless server.")
    return _require(module, pip_name)


def _screenshots_dir() -> Path:
    from config import CONFIG

    root = Path(CONFIG.data_dir) / "screenshots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _save_png(data: bytes, prefix: str) -> dict[str, Any]:
    if not data.startswith(b"\x89PNG"):
        raise OSControlError("Capture did not return a valid PNG — nothing saved, nothing invented.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    path = _screenshots_dir() / f"{prefix}-{stamp}.png"
    path.write_bytes(data)
    return {"path": str(path), "bytes": len(data), "captured_at": stamp}


# ---- Local machine: reads (L1) ----

def system_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "system": platform.system(), "release": platform.release(),
        "machine": platform.machine(), "python": sys.version.split()[0],
        "hostname": platform.node(),
        "cpu_count": os.cpu_count(),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        psutil = _require("psutil", "psutil")
        vm = psutil.virtual_memory()
        info["memory"] = {"total_bytes": vm.total, "available_bytes": vm.available,
                          "percent_used": round(vm.percent, 1)}
        info["disk_root"] = dict(psutil.disk_usage("/")._asdict())
        info["boot_time_unix"] = int(psutil.boot_time())
        info["uptime_seconds"] = int(time.time() - psutil.boot_time())
        try:
            info["load_average"] = [round(v, 2) for v in psutil.getloadavg()]
        except (AttributeError, OSError):
            info["load_average"] = None
    except OSControlError:
        info["memory"] = None
        info["detail"] = "psutil not installed — memory/disk/uptime unavailable (pip install psutil)"
    return info


def list_processes(limit: int = 50) -> dict[str, Any]:
    psutil = _require("psutil", "psutil")
    limit = max(1, min(int(limit or 50), 300))
    rows = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent", "status"]):
        try:
            entry = proc.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        rows.append({"pid": entry.get("pid"), "name": entry.get("name"),
                     "cpu_percent": entry.get("cpu_percent"),
                     "memory_percent": (round(entry["memory_percent"], 2)
                                        if entry.get("memory_percent") is not None else None),
                     "status": entry.get("status")})
        if len(rows) >= limit:
            break
    return {"processes": rows, "count_returned": len(rows), "limit": limit,
            "note": "cpu_percent is an instantaneous sample; the first sample per "
                    "process often reads 0.0 — names/pids/mem are the reliable fields."}


def window_list() -> dict[str, Any]:
    gw = _require_gui("pygetwindow", "pygetwindow")
    titles = [w.title for w in gw.getAllWindows() if (w.title or "").strip()]
    return {"windows": titles, "count": len(titles)}


# ---- Local machine: actions (approval-gated L3 at the tool layer) ----

def launch_app(target: str) -> dict[str, Any]:
    if not target or len(target) > 300:
        raise OSControlError("App target must be a short name or path.")
    target = target.strip()
    kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                              "close_fds": True}
    if sys.platform == "darwin" and not Path(target).exists() and "/" not in target:
        proc = subprocess.Popen(["open", "-a", target], **kwargs)
        return {"target": target, "launched_via": "open -a", "pid": proc.pid}
    resolved = shutil.which(target) or (target if Path(target).exists() else None)
    if resolved is None:
        raise OSControlError(
            f"Cannot find '{target}' on PATH or as a path on this machine. "
            "Use the full path or a command name installed here.")
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen([resolved], **kwargs)
    return {"target": target, "resolved": resolved, "pid": proc.pid}


def focus_window(title: str) -> dict[str, Any]:
    gw = _require_gui("pygetwindow", "pygetwindow")
    matches = gw.getWindowsWithTitle(title or "")
    if not matches:
        raise OSControlError(f"No window matches '{title}'. Call os_window_list to see open windows.")
    win = matches[0]
    win.activate()
    return {"focused": win.title}


def type_text(text: str) -> dict[str, Any]:
    text = "" if text is None else str(text)
    if not text:
        raise OSControlError("Nothing to type.")
    if len(text) > 5000:
        raise OSControlError("Refusing to type more than 5000 characters in one action.")
    if _has("pynput"):
        pynput = _require_gui("pynput", "pynput")
        from pynput.keyboard import Controller

        Controller().type(text)
        engine = "pynput (unicode-safe)"
    else:
        gui = _require_gui("pyautogui", "PyAutoGUI")
        gui.write(text, interval=0.005)
        engine = "pyautogui (ASCII)"
    return {"typed_chars": len(text), "engine": engine,
            "note": "Typed into the currently focused window on this machine."}


def press_keys(keys: list[str]) -> dict[str, Any]:
    keys = [str(k).strip() for k in (keys or []) if str(k).strip()]
    if not keys or len(keys) > 6:
        raise OSControlError("Provide 1–6 key names, e.g. ['ctrl','l'] or ['enter'].")
    gui = _require_gui("pyautogui", "PyAutoGUI")
    if len(keys) == 1:
        gui.press(keys[0])
    else:
        gui.hotkey(*keys)
    return {"keys": keys, "action": "press" if len(keys) == 1 else "hotkey"}


def click(x: int, y: int, button: str = "left") -> dict[str, Any]:
    if button not in ("left", "right", "middle"):
        raise OSControlError("Button must be left, right or middle.")
    gui = _require_gui("pyautogui", "PyAutoGUI")
    gui.click(x=int(x), y=int(y), button=button)
    return {"x": int(x), "y": int(y), "button": button}


def screenshot() -> dict[str, Any]:
    gui = _require_gui("pyautogui", "PyAutoGUI")
    import io

    buffer = io.BytesIO()
    gui.screenshot().save(buffer, format="PNG")
    saved = _save_png(buffer.getvalue(), "os")
    return {**saved, "source": "local machine",
            "note": "Saved on this machine only. Use the vision tool to describe it."}


def open_url(url: str) -> dict[str, Any]:
    import urllib.parse
    import webbrowser

    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise OSControlError("Only http/https URLs with a host can be opened.")
    opened = webbrowser.open(url)
    return {"url": url, "opened": bool(opened)}


# ---- Android phone via ADB ----

def _adb_binary() -> str:
    path = _find_adb()
    if not path:
        raise OSControlError(f"adb not found on this machine. {ADB_HINT}")
    return path


def _run_adb(args: list[str], timeout: float = 30.0, binary: bool = False):
    adb = _adb_binary()
    try:
        proc = subprocess.run([adb, *args], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise OSControlError(f"adb timed out after {timeout:.0f}s ({' '.join(args[:2])}…).")
    except OSError as exc:
        raise OSControlError(f"Could not run adb ({exc.__class__.__name__}). {ADB_HINT}")
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        raise OSControlError(f"adb failed: {err[:300] or 'exit ' + str(proc.returncode)}")
    if binary:
        return proc.stdout
    return (proc.stdout or b"").decode("utf-8", "replace")


def adb_status() -> dict[str, Any]:
    path = _find_adb()
    if not path:
        return {"adb_available": False, "adb_path": None, "version": None,
                "devices": [], "detail": ADB_HINT}
    try:
        version_line = _run_adb(["version"]).splitlines()[0]
    except (OSControlError, IndexError):
        version_line = None
    return {"adb_available": True, "adb_path": path, "version": version_line,
            "devices": adb_devices()}


def adb_devices() -> list[dict[str, Any]]:
    raw = _run_adb(["devices"])
    devices = []
    for line in raw.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            devices.append({"serial": parts[0], "state": parts[1]})
    return devices


def _target_serial(serial: str | None) -> str:
    devices = adb_devices()
    if serial:
        match = next((d for d in devices if d["serial"] == serial), None)
        if match is None:
            raise OSControlError(f"Device {serial} is not connected. Connected: "
                                 f"{[d['serial'] for d in devices] or 'none'}.")
        if match["state"] != "device":
            raise OSControlError(f"Device {serial} is '{match['state']}' — authorise the "
                                 "debugging prompt on the phone, then retry.")
        return serial
    ready = [d for d in devices if d["state"] == "device"]
    if ready:
        return ready[0]["serial"]
    if any(d["state"] == "unauthorized" for d in devices):
        raise OSControlError("A phone is connected but not authorised: tap 'Allow USB/Wireless "
                             "debugging' on the phone, then retry.")
    raise OSControlError("No authorised Android device found. Pair the phone first — "
                         "USB debugging or Wireless debugging (docs/OS_CONTROL.md#phone).")


def phone_status() -> dict[str, Any]:
    status = adb_status()
    status["ready"] = False
    if status["adb_available"]:
        ready = [d for d in status["devices"] if d["state"] == "device"]
        status["ready"] = bool(ready)
        status["detail"] = ("authorised device ready" if ready else
                            "adb present but no authorised device — pair the phone "
                            "(see docs/OS_CONTROL.md#phone)")
    return status


def phone_doctor() -> dict[str, Any]:
    """Diagnose exactly why the phone is/isn't connected, attempt the safe
    automatic repairs (adb server start, offline reconnect), and name the
    single next action — usually a tap only Sir can make on the phone."""
    checks: list[dict[str, Any]] = []
    acted: list[str] = []
    devices: list[dict[str, Any]] = []
    adb_path = _find_adb()
    checks.append({
        "check": "adb binary", "ok": bool(adb_path),
        "detail": (f"found at {adb_path}" if adb_path else
                   "missing — automatic install: python scripts/setup_os_control.py "
                   f"--install (downloads {_platform_tools_url()}), or ask JARVIS "
                   "'set yourself up'")})
    ready_serial = None
    if adb_path:
        try:
            version = _run_adb(["version"]).splitlines()[0]
            checks.append({"check": "adb server", "ok": True, "detail": version})
        except (OSControlError, IndexError) as exc:
            checks.append({"check": "adb server", "ok": False, "detail": str(exc)[:200]})
        try:
            devices = adb_devices()
        except OSControlError as exc:
            checks.append({"check": "device list", "ok": False, "detail": str(exc)[:200]})
        if any(d["state"] == "offline" for d in devices):
            try:
                _run_adb(["reconnect"], timeout=15)
                acted.append("ran 'adb reconnect' to revive offline device(s)")
                devices = adb_devices()
            except OSControlError:
                acted.append("'adb reconnect' attempted but the device stayed offline")
        for device in devices:
            state = device["state"]
            advice = {
                "device": "authorised and ready",
                "unauthorized": "tap ALLOW on the phone ('Allow USB debugging?' prompt) — "
                                "only Sir can do this tap",
                "offline": "link dropped — unplug/replug USB, or toggle USB debugging off/on; "
                           "for Wi-Fi, re-read the port in Wireless debugging and reconnect",
            }.get(state, f"state '{state}' — unplug/reconnect, then run scripts/pair_phone.py")
            checks.append({"check": f"device {device['serial']}", "ok": state == "device",
                           "detail": advice})
            if state == "device" and ready_serial is None:
                ready_serial = device["serial"]
        if ready_serial:
            try:
                model = _adb_shell(ready_serial, "getprop", "ro.product.model").strip()
                checks.append({"check": "phone responds", "ok": bool(model),
                               "detail": f"model: {model or 'unknown'}"})
            except OSControlError as exc:
                checks.append({"check": "phone responds", "ok": False,
                               "detail": str(exc)[:200]})
    if ready_serial:
        nxt = "Connected — JARVIS can control the phone now (each action still asks approval)."
    elif not adb_path:
        nxt = "Run: python scripts/setup_os_control.py --install  (installs Python libraries AND auto-downloads adb)"
    elif any(d["state"] == "unauthorized" for d in devices):
        nxt = "On the PHONE: tap Allow on the USB/Wireless debugging prompt. JARVIS will see it instantly."
    elif any(d["state"] == "offline" for d in devices):
        nxt = "Reconnect the phone (USB replug or Wireless-debugging port refresh), then say 'phone doctor' again."
    else:
        nxt = ("No device seen: enable Developer options -> USB debugging (USB cable) or "
               "Wireless debugging, then run: python scripts/pair_phone.py")
    return {"checks": checks, "devices": devices, "ready": bool(ready_serial),
            "ready_serial": ready_serial, "auto_repairs_attempted": acted,
            "next_action_for_sir": nxt,
            "rule": "The phone's Allow tap and first-time Developer-options enable are "
                    "Android's own locks — Sir does those two taps; everything else here is automatic."}


def _adb_shell(serial: str | None, *shell_args: str, timeout: float = 30.0) -> str:
    target = _target_serial(serial)
    return _run_adb(["-s", target, "shell", *shell_args], timeout=timeout)


def phone_info(serial: str | None = None) -> dict[str, Any]:
    target = _target_serial(serial)
    def prop(name: str) -> str:
        return _adb_shell(target, "getprop", name).strip()
    battery_raw = _adb_shell(target, "dumpsys", "battery")
    battery = {}
    for line in battery_raw.splitlines():
        match = re.match(r"\s*(level|status|temperature):\s*(.+)", line)
        if match:
            battery[match.group(1)] = match.group(2).strip()
    return {"serial": target, "model": prop("ro.product.model"),
            "manufacturer": prop("ro.product.manufacturer"),
            "android_release": prop("ro.build.version.release"),
            "device": prop("ro.product.device"), "battery": battery,
            "screen": _adb_shell(target, "wm", "size").strip()}


def phone_shell(command: str, serial: str | None = None) -> dict[str, Any]:
    command = str(command or "").strip()
    if not command or len(command) > 2000:
        raise OSControlError("Command must be 1–2000 characters.")
    argv = shlex.split(command)
    if not argv:
        raise OSControlError("Empty command.")
    out = _adb_shell(serial, *argv, timeout=60)
    return {"serial": _target_serial(serial), "command": command,
            "output": out[:8000]}


def phone_tap(x: int, y: int, serial: str | None = None) -> dict[str, Any]:
    _adb_shell(serial, "input", "tap", str(int(x)), str(int(y)))
    return {"x": int(x), "y": int(y), "action": "tap"}


def phone_swipe(x1: int, y1: int, x2: int, y2: int,
                duration_ms: int = 300, serial: str | None = None) -> dict[str, Any]:
    _adb_shell(serial, "input", "swipe", str(int(x1)), str(int(y1)),
               str(int(x2)), str(int(y2)), str(int(duration_ms)))
    return {"from": [int(x1), int(y1)], "to": [int(x2), int(y2)],
            "duration_ms": int(duration_ms), "action": "swipe"}


_KEYEVENT_CODES = {
    "home": "3", "back": "4", "power": "26", "enter": "66", "space": "62",
    "backspace": "67", "delete": "112", "tab": "61", "escape": "111",
    "volume_up": "24", "volume_down": "25", "camera": "27",
    "app_switch": "187", "notifications": "288",
}


def phone_keyevent(key: str, serial: str | None = None) -> dict[str, Any]:
    key = str(key or "").strip().lower()
    code = _KEYEVENT_CODES.get(key) or (key if key.isdigit() else None)
    if code is None:
        raise OSControlError(f"Unknown key '{key}'. Named keys: {sorted(_KEYEVENT_CODES)} — "
                             "or pass a numeric Android keyevent code.")
    _adb_shell(serial, "input", "keyevent", code)
    return {"key": key, "code": code, "action": "keyevent"}


def phone_launch_app(package: str, serial: str | None = None) -> dict[str, Any]:
    package = str(package or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.]+", package):
        raise OSControlError("Package must look like com.example.app (letters, digits, dots, underscores).")
    out = _adb_shell(serial, "monkey", "-p", package,
                     "-c", "android.intent.category.LAUNCHER", "1")
    if "No activities found" in out or "monkey aborted" in out.lower():
        raise OSControlError(f"Package '{package}' has no launchable activity on this phone "
                             "(check the package name in the app drawer / Play Store listing).")
    return {"package": package, "action": "launched via monkey LAUNCHER intent"}


def phone_screenshot(serial: str | None = None) -> dict[str, Any]:
    target = _target_serial(serial)
    data = _run_adb(["-s", target, "exec-out", "screencap", "-p"], timeout=60, binary=True)
    saved = _save_png(data, "phone")
    return {**saved, "serial": target, "source": "phone screen",
            "note": "Saved on the JARVIS machine. Use the vision tool to describe it."}


# ---- Remote node (paired device running node_agent.py) ----

def _node_config() -> tuple[str, str, str]:
    url = (os.environ.get("JARVIS_NODE_URL") or "").strip().rstrip("/")
    token = (os.environ.get("JARVIS_NODE_TOKEN") or "").strip()
    source = "environment"
    if not url:
        try:
            from config import CONFIG

            cfg_path = Path(CONFIG.data_dir) / "node_config.json"
            if cfg_path.exists():
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                url = str(cfg.get("url") or "").strip().rstrip("/")
                token = str(cfg.get("token") or "").strip()
                source = str(cfg_path)
        except Exception:  # noqa: BLE001 - config absence must stay a plain state, not a crash
            url, token, source = "", "", "none"
    if not url:
        return "", "", "none"
    return url, token, source


def _node_request(method: str, path: str, payload: dict[str, Any] | None = None,
                  timeout: float = 30.0) -> dict[str, Any]:
    url, token, _source = _node_config()
    if not url:
        raise OSControlError("No node paired. Run node_agent.py on the device, then set "
                             "JARVIS_NODE_URL and JARVIS_NODE_TOKEN (docs/OS_CONTROL.md#node).")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Jarvis-Token", token)
    try:
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise OSControlError(f"Node refused the request (HTTP {exc.code}). "
                             "Check the node token pairing.") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise OSControlError(f"Node unreachable at {url} ({exc.__class__.__name__}). "
                             "Is node_agent.py running on that device and on the same "
                             "network/VPN?") from exc


def node_status() -> dict[str, Any]:
    url, _token, source = _node_config()
    if not url:
        return {"configured": False, "url": None, "reachable": False,
                "detail": "No node paired. Run node_agent.py on the PC/phone, then set "
                          "JARVIS_NODE_URL + JARVIS_NODE_TOKEN in the environment or "
                          "data/node_config.json (docs/OS_CONTROL.md#node)."}
    try:
        report = _node_request("GET", "/status", timeout=10)
        return {"configured": True, "url": url, "source": source, "reachable": True,
                "node": report}
    except OSControlError as exc:
        return {"configured": True, "url": url, "source": source, "reachable": False,
                "detail": str(exc)}


def node_run(action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    if action not in NODE_ACTIONS:
        raise OSControlError(f"Unknown node action '{action}'. Allowed: {', '.join(NODE_ACTIONS)}.")
    result = _node_request("POST", "/action",
                           {"action": action, "params": params or {}}, timeout=90)
    # Node screenshots arrive base64 — persist them here like every other capture.
    encoded = result.get("screenshot_base64")
    if isinstance(encoded, str) and encoded:
        try:
            saved = _save_png(base64.b64decode(encoded), "node")
            result = {k: v for k, v in result.items() if k != "screenshot_base64"}
            result["saved_screenshot"] = saved
        except Exception:  # noqa: BLE001 - a bad capture must not lose the action result
            result = {k: v for k, v in result.items() if k != "screenshot_base64"}
            result["screenshot_note"] = "Node screenshot could not be decoded/saved here."
    return result


def run_setup() -> dict[str, Any]:
    """Run the one-command installer against THIS machine (pip libraries +
    platform-tools auto-download), invoked as the approval-gated
    ``os_setup_run`` tool so Sir can say 'set yourself up, JARVIS'.
    Output is returned as a tail; the full log streams to the installer's
    own stdout capture here — nothing is invented if it fails."""
    script = Path(__file__).parent / "scripts" / "setup_os_control.py"
    if not script.exists():
        raise OSControlError(f"Setup script not found at {script}.")
    try:
        proc = subprocess.run([sys.executable, str(script), "--install"],
                              cwd=str(Path(__file__).parent),
                              capture_output=True, text=True, timeout=1500)
    except subprocess.TimeoutExpired:
        raise OSControlError("Setup timed out after 25 minutes — check the network and "
                             "re-run: python scripts/setup_os_control.py --install")
    tail = ((proc.stdout or "") + (proc.stderr or ""))[-4000:]
    return {"returncode": proc.returncode, "success": proc.returncode == 0,
            "output_tail": tail,
            "capabilities_after": capabilities()["verdicts"]}
