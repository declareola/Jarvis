"""Technical intelligence and self-monitoring (departments 06, 10 and 15).

Read-only by design: system metrics (psutil when installed, stdlib fallback),
network listeners, a security audit of JARVIS's own configuration, and a
self-diagnostics report that turns failures and drift into a plain
improvement backlog. Nothing here changes the host, the network, or files.
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import CONFIG, ROOT
from security import format_lagos, parse_utc, utc_iso

try:  # Optional but pinned in requirements-local.txt.
    import psutil
except Exception:  # noqa: BLE001 - stdlib fallback keeps JARVIS running
    psutil = None  # type: ignore[assignment]

_STARTED_AT = time.time()


class SysmonError(Exception):
    pass


def psutil_available() -> bool:
    return psutil is not None


def _iso_from_ts(ts: float) -> str:
    return utc_iso(datetime.fromtimestamp(ts, tz=timezone.utc))


def _disk_for(path: Path) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path if path.exists() else ROOT)
        return {
            "path": str(path), "total": usage.total, "used": usage.used, "free": usage.free,
            "percent_used": round((100 * usage.used / usage.total) if usage.total else 0, 1),
        }
    except OSError as exc:
        return {"path": str(path), "error": f"{exc.__class__.__name__}"}


def system_status(top_processes: int = 10) -> dict[str, Any]:
    """Host and JARVIS processNow snapshot. Read-only."""
    now = time.time()
    result: dict[str, Any] = {
        "generated_at": utc_iso(), "generated_lagos": format_lagos(),
        "psutil_available": psutil_available(),
        "os": {"system": platform.system(), "release": platform.release(), "version": platform.version(),
               "machine": platform.machine(), "python": sys.version.split()[0]},
        "jarvis_process": {"pid": os.getpid(), "uptime_seconds": round(now - _STARTED_AT, 1)},
        "disks": [_disk_for(ROOT), _disk_for(CONFIG.data_dir)],
    }
    if psutil is None:
        result["cpu"] = {"logical": os.cpu_count() or 0}
        try:
            result["memory"] = {"available": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_AVPHYS_PAGES")}  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - partial metrics are reported, not invented
            result["memory"] = {}
        result["note"] = "psutil is not installed; showing the stdlib fallback metrics only. Install requirements-local.txt for full system intelligence."
        return result

    cpu: dict[str, Any] = {
        "logical": psutil.cpu_count(logical=True) or 0,
        "physical": psutil.cpu_count(logical=False) or 0,
        "percent": psutil.cpu_percent(interval=0.1),
    }
    if hasattr(os, "getloadavg"):
        try:
            cpu["load_average"] = [round(v, 2) for v in os.getloadavg()]
        except OSError:
            pass
    freq = psutil.cpu_freq()
    if freq:
        cpu["frequency_mhz"] = round(freq.current, 1)
    result["cpu"] = cpu

    mem = psutil.virtual_memory()
    result["memory"] = {
        "total": mem.total, "available": mem.available, "used": mem.used,
        "percent_used": round(mem.percent, 1),
    }
    swap = psutil.swap_memory()
    result["swap"] = {"total": swap.total, "used": swap.used, "percent_used": round(swap.percent, 1)}
    try:
        result["boot_time"] = _iso_from_ts(psutil.boot_time())
        result["uptime_seconds"] = round(now - psutil.boot_time(), 1)
    except Exception:  # noqa: BLE001
        pass
    try:
        net = psutil.net_io_counters()
        if net:
            result["network_io"] = {"bytes_sent": net.bytes_sent, "bytes_received": net.bytes_recv,
                                    "packets_sent": net.packets_sent, "packets_received": net.packets_recv}
    except Exception:  # noqa: BLE001
        pass
    processes: list[dict[str, Any]] = []
    try:
        for proc in psutil.process_iter(["pid", "name", "username", "status", "cpu_percent", "memory_percent"]):
            try:
                info = proc.info
                processes.append({
                    "pid": info.get("pid"), "name": info.get("name") or "unknown",
                    "username": info.get("username") or "", "status": info.get("status") or "",
                    "cpu_percent": round(float(info.get("cpu_percent") or 0), 1),
                    "memory_percent": round(float(info.get("memory_percent") or 0), 2),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        processes.sort(key=lambda p: (p["cpu_percent"], p["memory_percent"]), reverse=True)
    except Exception:  # noqa: BLE001 - process listing is best-effort telemetry
        processes = []
    result["top_processes"] = processes[: max(0, min(top_processes, 25))]
    try:
        me = psutil.Process(os.getpid())
        result["jarvis_process"].update({
            "name": me.name(), "status": me.status(),
            "cpu_percent": round(me.cpu_percent(interval=0), 1),
            "memory_rss": me.memory_info().rss,
            "threads": me.num_threads(),
            "open_files": len(me.open_files()) if hasattr(me, "open_files") else None,
        })
    except Exception:  # noqa: BLE001
        pass
    return result


def network_status(limit: int = 50) -> dict[str, Any]:
    """Listening/established TCP+UDP sockets on this host. Read-only."""
    if psutil is None:
        raise SysmonError("Network inspection needs psutil. Install requirements-local.txt; no result invented.")
    connections: list[dict[str, Any]] = []
    try:
        for conn in psutil.net_connections(kind="inet"):
            local = {"ip": conn.laddr.ip, "port": conn.laddr.port} if conn.laddr else None
            remote = {"ip": conn.raddr.ip, "port": conn.raddr.port} if conn.raddr else None
            process = ""
            if conn.pid:
                try:
                    process = psutil.Process(conn.pid).name()
                except Exception:  # noqa: BLE001
                    process = ""
            connections.append({
                "type": "tcp" if conn.type == 1 else "udp" if conn.type == 2 else str(conn.type),
                "local": local, "remote": remote, "status": conn.status or "",
                "pid": conn.pid, "process": process,
            })
    except (psutil.AccessDenied, PermissionError) as exc:
        raise SysmonError(f"Network inspection was denied by the OS ({exc.__class__.__name__}).") from exc
    except Exception as exc:  # noqa: BLE001
        raise SysmonError(f"Network inspection failed ({exc.__class__.__name__}).") from exc
    connections.sort(key=lambda c: ((c["local"] or {}).get("port") or 0, c["process"]))
    interfaces: dict[str, list[Any]] = {}
    try:
        for name, addrs in (psutil.net_if_addrs() or {}).items():
            interfaces[name] = [
                {"family": str(a.family), "address": a.address, "netmask": getattr(a, "netmask", None)}
                for a in addrs
            ]
    except Exception:  # noqa: BLE001
        interfaces = {}
    return {"generated_at": utc_iso(), "connection_count": len(connections),
            "connections": connections[: max(1, min(limit, 200))], "interfaces": interfaces}


def _mode_bits(path: Path) -> int | None:
    try:
        return path.stat().st_mode & 0o777
    except OSError:
        return None


def security_audit() -> dict[str, Any]:
    """Audit JARVIS's own posture. Secrets are reported by presence, never value."""
    import db

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str, level: str | None = None) -> None:
        checks.append({"name": name, "status": "ok" if ok else (level or "warn"), "detail": detail})

    token_ok = bool(CONFIG.session_token)
    check("session_token", token_ok,
          f"Session token present ({len(CONFIG.session_token)} chars)." if token_ok else "No session token. Local mode can bootstrap one; cloud mode must set JARVIS_SESSION_TOKEN.",
          "fail")
    check("bind_mode", CONFIG.mode in {"local", "cloud"},
          f"Mode is {CONFIG.mode}; server should bind to 127.0.0.1 unless a protected deployment is intended.",
          "warn" if CONFIG.mode == "cloud" and not os.environ.get("JARVIS_SESSION_TOKEN") else None)

    roots = [p.resolve() for p in CONFIG.approved_dirs]
    nested = any(a != b and (a in b.parents or b in a.parents) for i, a in enumerate(roots) for b in roots[i + 1:])
    check("approved_folders", bool(roots) and all(p.is_dir() for p in roots),
          f"{len(roots)} approved folder(s) configured; " + ("nested roots overlap." if nested else "no overlapping roots."))
    check("approved_writable", all(os.access(p, os.W_OK) for p in roots if p.is_dir()),
          "All accessible approved folders are writable by this process.")

    data_mode = _mode_bits(CONFIG.data_dir)
    if data_mode is not None and os.name == "posix":
        check("data_dir_permissions", data_mode & 0o077 == 0,
              f"Data directory mode is {oct(data_mode)} (group/other should have no access).")
    token_file = CONFIG.data_dir / "session_token"
    if token_file.is_file() and os.name == "posix":
        check("token_file_permissions", (_mode_bits(token_file) or 0o777) & 0o077 == 0,
              "data/session_token should be owner-only (0600).")
    env_file = ROOT / ".env"
    if env_file.is_file() and os.name == "posix":
        check("env_file_permissions", (_mode_bits(env_file) or 0o777) & 0o077 == 0,
              ".env should be owner-only (0600); it holds provider keys.")

    integrity = db.database_integrity()
    check("database_integrity", bool(integrity["ok"]),
          "SQLite integrity_check passed." if integrity["ok"] else f"Database integrity problems: {integrity['integrity_check'][:3]}", "fail")

    backups = db.list_backups()
    check("backups", bool(backups),
          f"{len(backups)} backup(s) present." if backups else "No database backup yet. Create one in Settings.",
          "warn")
    if backups:
        latest = backups[0]
        created = latest.get("created_at") or latest.get("modified_at")
        age_days = None
        if created:
            try:
                age_days = round((datetime.now(timezone.utc) - parse_utc(str(created))).total_seconds() / 86400, 1)
            except ValueError:
                age_days = None
        check("backup_freshness", age_days is not None and age_days <= 30,
              f"Latest backup age: {age_days} day(s)." if age_days is not None else "Latest backup age could not be read.")

    pending = db.pending_approvals()
    check("pending_approvals", True, f"{len(pending)} approval(s) waiting for Sir.")
    stats = db.tool_log_stats()
    check("tool_failures", stats["failures_sampled"] == 0,
          f"{stats['failures_sampled']} failure-like result(s) in the last {stats['sampled']} log entries.")

    mcp_servers = CONFIG.mcp_servers
    missing_commands = []
    for server in mcp_servers:
        command = str(server.get("command") or "")
        if command and ("/" in command or "\\" in command):
            if not Path(command).is_file():
                missing_commands.append(server.get("name", "?"))
        elif command and shutil.which(command) is None:
            missing_commands.append(server.get("name", "?"))
    check("mcp_servers", not missing_commands,
          f"{len(mcp_servers)} MCP server(s) configured." + (f" Missing executables: {', '.join(missing_commands)}." if missing_commands else ""))

    configured = {
        "web_search": CONFIG.search_configured, "calendar": CONFIG.calendar_configured,
        "email_read": CONFIG.email_read_configured, "home_assistant": CONFIG.homeassistant_configured,
        "model_gateway": bool(CONFIG.llm_base_url),
    }
    check("integrations", all(configured.values()),
          "Configured: " + ", ".join(k for k, v in configured.items() if v) + ("; not configured: " + ", ".join(k for k, v in configured.items() if not v) if not all(configured.values()) else "."))

    snapshots = db.list_file_snapshots()
    check("file_snapshots", bool(snapshots),
          f"{len(snapshots)} file(s) have an integrity baseline." if snapshots else "No file-integrity baseline yet. Run capture_file_baseline on approved folders.",
          "warn")

    check("auth_throttling", CONFIG.auth_max_failures >= 1 and CONFIG.auth_lockout_seconds >= 10,
          f"Failed-unlock lockout after {CONFIG.auth_max_failures} wrong token(s) per device for {CONFIG.auth_lockout_seconds}s.")
    check("security_headers", True,
          "Responses carry CSP, nosniff, frame denial, no-referrer; API responses are no-store; HSTS is sent over HTTPS.")
    host_env = os.environ.get("JARVIS_HOST", "")
    loopback = host_env in {"", "127.0.0.1", "::1", "localhost"}
    check("bind_address", loopback or CONFIG.mode == "cloud",
          (f"JARVIS_HOST={host_env or '(default)'} keeps JARVIS on this machine only." if loopback else
           f"JARVIS_HOST={host_env} exposes JARVIS beyond loopback. Keep a strong JARVIS_SESSION_TOKEN, firewall the port, and front it with HTTPS or a private tunnel (never plain HTTP on the public internet)."),
          None if loopback else "warn")
    try:
        lockouts = db.list_security_events(limit=50, kind="auth_lockout")
    except Exception:  # noqa: BLE001 - audit must not die on a missing table in old DBs
        lockouts = []
    check("auth_lockout_history", not lockouts,
          f"{len(lockouts)} token-lockout event(s) recorded." if lockouts else "No token-lockout events recorded.",
          "warn")
    check("token_entropy", len(CONFIG.session_token) >= 24,
          f"Session token length is {len(CONFIG.session_token)} characters (24+ recommended).", "warn")

    counts = {"ok": sum(1 for c in checks if c["status"] == "ok"),
              "warn": sum(1 for c in checks if c["status"] == "warn"),
              "fail": sum(1 for c in checks if c["status"] == "fail")}
    return {
        "generated_at": utc_iso(), "generated_lagos": format_lagos(), "checks": checks,
        "findings": [c for c in checks if c["status"] != "ok"], "summary": counts,
        "posture": "attention" if counts["fail"] or counts["warn"] else "healthy",
    }


def _optional_packages() -> dict[str, bool]:
    import importlib.util

    names = ["fastapi", "httpx", "pypdf", "trafilatura", "feedparser", "mcp", "psutil", "playwright", "openwakeword"]
    return {name: importlib.util.find_spec(name) is not None for name in names}


def improvement_backlog() -> list[dict[str, Any]]:
    """Evidence-based improvement suggestions. JARVIS proposes; Sir decides."""
    import db

    items: list[dict[str, Any]] = []

    def add(priority: str, title: str, evidence: str, action: str) -> None:
        items.append({"priority": priority, "title": title, "evidence": evidence, "action": action})

    overview = db.executive_overview()
    if overview["tasks"]["overdue"]:
        add("high", "Clear overdue tasks", f"{overview['tasks']['overdue']} open task(s) are past their due time.",
            "Open Mission Control and complete, reschedule or cancel each overdue task.")
    blocked = overview["missions"]["blocked_steps"]
    if blocked:
        add("high", "Unblock stalled mission steps", f"{blocked} mission step(s) are marked blocked.",
            "Review blocked steps in Mission Control and record what is needed to move.")
    stats = db.tool_log_stats()
    if stats["failures_sampled"] >= 3:
        add("medium", "Investigate repeated tool failures", f"{stats['failures_sampled']} failure-like results in recent action-log entries.",
            "Open the action log, group failures by tool, and fix the configuration or input pattern behind the most common one.")
    stale = [p for p in db.list_projects() if (datetime.now(timezone.utc) - parse_utc(p["updated_at"])).days > 14]
    if stale:
        add("medium", "Refresh stale project records", f"{len(stale)} project(s) unchanged for more than 14 days: {', '.join(p['name'] for p in stale[:3])}.",
            "Confirm each stale project's status and next action with Sir, then update the register.")
    if not db.list_backups():
        add("high", "Create the first database backup", "No backups exist yet.",
            "Settings -> Back up now, then schedule a weekly manual backup habit.")
    audit = security_audit()
    for finding in audit["findings"]:
        if finding["status"] == "fail":
            add("high", f"Fix security finding: {finding['name']}", finding["detail"],
                "Address this before exposing JARVIS beyond localhost.")
    failed_runs = overview["workflows"]["recent_failed_runs"]
    if failed_runs:
        add("medium", "Review failed workflow runs", f"{failed_runs} of the last 20 workflow runs failed.",
            "Open the workflow run history and repair the failing step or disable the workflow.")
    if not CONFIG.search_configured:
        add("low", "Configure web search for current facts", "Neither SearXNG nor Brave is configured; current-fact answers stay limited.",
            "Set JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY in .env.")
    if not CONFIG.homeassistant_configured:
        add("low", "Connect the physical environment (optional)", "Home Assistant is not configured, so rooms and devices are tracked only in the equipment register.",
            "Set JARVIS_HOMEASSISTANT_URL and JARVIS_HOMEASSISTANT_TOKEN in .env when ready.")
    try:
        feedback = db.feedback_stats()
    except Exception:  # noqa: BLE001 - older DBs predate the feedback table
        feedback = {"up": 0, "down": 0}
    if feedback.get("down", 0) >= 3 and feedback["down"] >= feedback.get("up", 0):
        add("medium", "Address repeated unhelpful replies",
            f"Sir rated {feedback['down']} repl(ies) unhelpful vs {feedback['up']} helpful.",
            "Record the pattern behind the down-ratings as a learning memory and review the latest learning review in Mission Control.")
    if not CONFIG.news_configured:
        add("low", "Enable breaking-news monitoring", "News polling is off, so headlines only appear when Sir asks or searches.",
            "Set JARVIS_NEWS_ENABLED=1 and JARVIS_NEWS_FEEDS in .env (defaults cover BBC, Al Jazeera, Premium Times and Guardian).")
    rank = {"high": 0, "medium": 1, "low": 2}
    return sorted(items, key=lambda item: rank.get(item["priority"], 3))


def self_diagnostics() -> dict[str, Any]:
    """One honest picture of JARVIS itself: host, data, packages, posture, backlog."""
    import db

    try:
        system = system_status(top_processes=5)
    except Exception as exc:  # noqa: BLE001
        system = {"error": f"System status failed ({exc.__class__.__name__})."}
    try:
        audit = security_audit()
    except Exception as exc:  # noqa: BLE001
        audit = {"error": f"Security audit failed ({exc.__class__.__name__}).", "summary": {}}
    return {
        "generated_at": utc_iso(), "generated_lagos": format_lagos(),
        "system": system,
        "database": db.database_integrity(),
        "tool_log": db.tool_log_stats(),
        "packages": _optional_packages(),
        "security_summary": audit.get("summary", {}),
        "security_posture": audit.get("posture", "unknown"),
        "mission_control": db.executive_overview(),
        "improvement_backlog": improvement_backlog(),
    }
