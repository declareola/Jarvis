"""External connectivity: Home Assistant-grade home/IoT control, a generic
gated HTTP connector for any REST API or device, MQTT publish (stdlib
sockets, no broker library), inbound webhook receivers for IoT triggers,
and one honest verification report across every surface JARVIS can reach.

Verification stance (Sir's request): every surface reports its *actual*
state — connected only when a live probe or a configured+authorised
client says so, configured when credentials exist but no live proof,
not_configured with the exact setup step. Nothing here invents a device,
a room state, or a connection.

Safety: ``http_request`` and ``mqtt_publish`` are approval-gated L3 tools.
The HTTP connector refuses URL-embedded credentials and cloud metadata
endpoints, caps time/size, and never follows credential leaks into logs
(the tool log redacts secret patterns as everywhere else). Webhook
receivers authenticate per-hook tokens from ``data/hooks.json`` and store
only a notification (sensitive-looking payloads are withheld, not stored).
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import socket
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ConnectivityError(Exception):
    pass


# ---- Generic gated HTTP connector (any REST API / smart device) ----

_BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "instance-data"}
_BLOCKED_IPS = {"169.254.169.254", "100.100.100.200", "fd00:ec2::254"}


def _guard_url(url: str) -> urllib.parse.SplitResult:
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        raise ConnectivityError("Only http/https URLs are allowed.")
    if not parsed.hostname:
        raise ConnectivityError("URL must include a host.")
    if parsed.username or parsed.password:
        raise ConnectivityError("Refusing URLs with embedded credentials — put secrets in headers instead (they are redacted from logs).")
    if parsed.hostname.lower() in _BLOCKED_HOSTS:
        raise ConnectivityError("Refusing cloud metadata endpoints.")
    try:
        if ipaddress.ip_address(parsed.hostname).compressed in _BLOCKED_IPS:
            raise ConnectivityError("Refusing cloud metadata endpoints.")
    except ValueError:
        pass  # a hostname, not a literal IP — metadata names blocked above
    return parsed


def http_request(method: str, url: str, headers: dict[str, str] | None = None,
                 body: str | None = None, timeout: float = 20.0) -> dict[str, Any]:
    method = (method or "GET").upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise ConnectivityError(f"Unsupported method '{method}'. Use GET/POST/PUT/PATCH/DELETE.")
    _guard_url(url)
    if body and method == "GET":
        raise ConnectivityError("GET requests carry no body here — use POST/PUT/PATCH to send data.")
    data = body.encode("utf-8") if body else None
    if data is not None and len(data) > 200_000:
        raise ConnectivityError("Request body exceeds the 200KB safety cap.")
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={str(k): str(v) for k, v in (headers or {}).items()})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(resp.status)
            content_type = resp.headers.get_content_type() if resp.headers else ""
            raw = resp.read(200_001)
    except urllib.error.HTTPError as exc:  # a 4xx/5xx is data, not a crash
        status = int(exc.code)
        content_type = ""
        try:
            raw = exc.read(200_001)
        except Exception:  # noqa: BLE001 - body already consumed/unavailable
            raw = b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectivityError(
            f"Could not reach {urllib.parse.urlparse(url).hostname} "
            f"({exc.__class__.__name__}). Check the address/network — nothing invented.") from exc
    truncated = len(raw) > 200_000
    return {
        "method": method, "url": url, "status": status,
        "ok": 200 <= status < 300, "content_type": content_type,
        "elapsed_ms": int((time.time() - started) * 1000),
        "truncated": truncated,
        "body": raw[:200_000].decode("utf-8", "replace"),
        "note": "Non-2xx responses are returned as data (ok:false), never fabricated.",
    }


# ---- MQTT publish (MQTT 3.1.1, QoS 0, stdlib sockets) ----

def _mqtt_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    env_host = (os.environ.get("JARVIS_MQTT_HOST") or "").strip()
    if env_host:
        cfg = {
            "host": env_host,
            "port": int(os.environ.get("JARVIS_MQTT_PORT") or 1883),
            "username": (os.environ.get("JARVIS_MQTT_USERNAME") or "").strip(),
            "password": (os.environ.get("JARVIS_MQTT_PASSWORD") or "").strip(),
            "client_id": (os.environ.get("JARVIS_MQTT_CLIENT_ID") or "jarvis").strip(),
            "source": "environment",
        }
        return cfg
    try:
        from config import CONFIG

        path = Path(CONFIG.data_dir) / "mqtt.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("host") and not str(data["host"]).startswith("PASTE_"):
            return {
                "host": str(data["host"]).strip(),
                "port": int(data.get("port") or 1883),
                "username": str(data.get("username") or "").strip(),
                "password": str(data.get("password") or "").strip(),
                "client_id": str(data.get("client_id") or "jarvis").strip(),
                "source": str(path),
            }
    except Exception:  # noqa: BLE001 - absence/corruption = not configured, plainly
        pass
    return {}


def mqtt_status() -> dict[str, Any]:
    cfg = _mqtt_config()
    if not cfg:
        return {"configured": False,
                "detail": "No MQTT broker configured. Set JARVIS_MQTT_HOST (+port/credentials) "
                          "in env or data/mqtt.json — e.g. a Mosquitto broker, or Home "
                          "Assistant's built-in MQTT (1883). See docs/CONNECTIVITY.md."}
    return {"configured": True, "host": cfg["host"], "port": cfg["port"],
            "client_id": cfg.get("client_id"), "username_set": bool(cfg.get("username")),
            "source": cfg.get("source"),
            "detail": "Broker configured. Publish performs a live connect+CONNACK check."}


def _mqtt_enc_string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _mqtt_enc_len(length: int) -> bytes:
    out = bytearray()
    while True:
        digit = length % 128
        length //= 128
        if length:
            digit |= 0x80
        out.append(digit)
        if not length:
            return bytes(out)


def _mqtt_packet(packet_type: int, body: bytes) -> bytes:
    return bytes([packet_type]) + _mqtt_enc_len(len(body)) + body


def _read_exact(sock: socket.socket, count: int) -> bytes:
    chunks = b""
    while len(chunks) < count:
        piece = sock.recv(count - len(chunks))
        if not piece:
            raise ConnectivityError("Broker closed the connection mid-handshake.")
        chunks += piece
    return chunks


def mqtt_publish(topic: str, payload: str, retain: bool = False,
                 timeout: float = 10.0) -> dict[str, Any]:
    cfg = _mqtt_config()
    if not cfg:
        raise ConnectivityError(
            "No MQTT broker configured (JARVIS_MQTT_HOST or data/mqtt.json). "
            "See docs/CONNECTIVITY.md.")
    topic = str(topic or "")
    if not topic or len(topic) > 1000 or "+" in topic or "#" in topic:
        raise ConnectivityError("Publish topic must be concrete (no wildcards), 1–1000 chars.")
    payload_bytes = str(payload or "").encode("utf-8")
    if len(payload_bytes) > 65_536:
        raise ConnectivityError("MQTT payload exceeds the 64KB safety cap.")
    flags = 0x02  # clean session
    if cfg.get("username"):
        flags |= 0x80
    if cfg.get("password"):
        flags |= 0x40
    variable = (_mqtt_enc_string("MQTT") + b"\x04" + bytes([flags])
                + struct.pack(">H", 60))
    payload_conn = _mqtt_enc_string(cfg.get("client_id") or "jarvis")
    if cfg.get("username"):
        payload_conn += _mqtt_enc_string(cfg["username"])
    if cfg.get("password"):
        payload_conn += _mqtt_enc_string(cfg["password"])
    host, port = cfg["host"], int(cfg["port"])
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except (OSError, ValueError) as exc:
        raise ConnectivityError(
            f"Could not connect to MQTT broker {host}:{port} "
            f"({exc.__class__.__name__}). Check host/port/firewall.") from exc
    try:
        sock.settimeout(timeout)
        sock.sendall(_mqtt_packet(0x10, variable + payload_conn))
        first = _read_exact(sock, 2)
        if first[0] & 0xF0 != 0x20:
            raise ConnectivityError("Broker did not return a CONNACK packet.")
        remaining = first[1]
        body = _read_exact(sock, remaining) if remaining else b""
        return_code = body[1] if len(body) >= 2 else -1
        if return_code != 0:
            meanings = {1: "unacceptable protocol version", 2: "client identifier rejected",
                        3: "broker unavailable", 4: "bad username/password",
                        5: "not authorised"}
            raise ConnectivityError(
                f"Broker refused the connection (code {return_code}: "
                f"{meanings.get(return_code, 'unknown')}).")
        publish_body = _mqtt_enc_string(topic) + payload_bytes
        sock.sendall(_mqtt_packet(0x31 if retain else 0x30, publish_body))
        sock.sendall(b"\xe0\x00")  # DISCONNECT
    except ConnectivityError:
        raise
    except (OSError, socket.timeout) as exc:
        raise ConnectivityError(
            f"MQTT exchange with {host}:{port} failed ({exc.__class__.__name__}).") from exc
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return {"topic": topic, "payload_chars": len(payload_bytes), "retain": bool(retain),
            "broker": f"{host}:{port}",
            "note": "QoS 0 published and broker-acknowledged at connect level (CONNACK 0). "
                    "Verify device-side if the actuator is critical."}


# ---- Inbound webhooks (IoT triggers → JARVIS notifications) ----

def _hooks_config() -> dict[str, Any]:
    try:
        from config import CONFIG

        path = Path(CONFIG.data_dir) / "hooks.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def hook_list() -> dict[str, Any]:
    hooks = _hooks_config()
    return {"hooks": [{"name": name, "description": str((cfg or {}).get("description") or "")}
                      for name, cfg in sorted(hooks.items())],
            "count": len(hooks),
            "note": "Tokens are never listed. Configure in data/hooks.json "
                    "(see docs/CONNECTIVITY.md)."}


def record_hook(name: str, token: str, payload_text: str) -> dict[str, Any]:
    import db

    entry = _hooks_config().get(name or "")
    expected = str((entry or {}).get("token") or "")
    if not entry or not expected or not hmac.compare_digest(str(token or ""), expected):
        raise ConnectivityError("Unknown hook name or bad hook token — nothing recorded.")
    message = f"Webhook '{name}' received: {(payload_text or '')[:300]}"
    try:
        db.add_notification("webhook", message)
    except ValueError:  # sensitive-looking payload: record the event, not the content
        db.add_notification("webhook", f"Webhook '{name}' received (content withheld by secret screen)")
    return {"recorded": True, "name": name}


# ---- Unified verification report ----

def _surface(name: str, state: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"surface": name, "state": state, "detail": detail, **extra}


def connectivity_report() -> dict[str, Any]:
    import appsync
    import home
    import oscontrol

    surfaces: list[dict[str, Any]] = []

    def add(name, fn):
        try:
            surfaces.append(fn())
        except Exception as exc:  # noqa: BLE001 - one bad surface must not blind the report
            surfaces.append(_surface(name, "unknown", f"check failed: {exc.__class__.__name__}"))

    def _ha():
        st = home.status()
        if not st.get("configured"):
            return _surface("home_assistant", "not_configured", st.get("detail", ""))
        if st.get("reachable"):
            return _surface("home_assistant", "connected", st.get("detail", ""), url=st.get("url"))
        return _surface("home_assistant", "configured", st.get("detail", ""), url=st.get("url"))

    def _google():
        st = appsync.google_status()
        state = "connected" if st["authorised"] else ("configured" if st["client_configured"] else "not_configured")
        return _surface("google_apps", state, st["detail"])

    def _microsoft():
        st = appsync.microsoft_status()
        state = "connected" if st["authorised"] else ("configured" if st["client_configured"] else "not_configured")
        return _surface("microsoft_apps", state, st["detail"])

    def _phone():
        st = oscontrol.phone_status()
        state = "connected" if st.get("ready") else ("configured" if st.get("adb_available") else "not_configured")
        return _surface("android_phone", state, str(st.get("detail", ""))[:300])

    def _node():
        st = oscontrol.node_status()
        state = "connected" if st.get("reachable") else ("configured" if st.get("configured") else "not_configured")
        return _surface("paired_node", state, str(st.get("detail") or "reachable" if st.get("reachable") else st.get("detail", ""))[:300])

    def _mqtt():
        st = mqtt_status()
        return _surface("mqtt_iot", "configured" if st["configured"] else "not_configured",
                        st["detail"][:300])

    def _mcp():
        from config import CONFIG

        servers = CONFIG.mcp_servers or []
        names = [str(s.get("name") or "(unnamed)") for s in servers if isinstance(s, dict)]
        state = "configured" if names else "not_configured"
        return _surface("mcp_servers", state,
                        (f"{len(names)} server(s) configured: {', '.join(names[:8])}. "
                         "Discovery spawns them on demand; non-read tools are approval-gated."
                         if names else
                         "No MCP servers configured (JARVIS_MCP_SERVERS or data/mcp_servers.json). "
                         "Any MCP server Sir configures becomes JARVIS-callable. See mcp_servers.example.json."),
                        servers=names)

    def _browser():
        import browserops

        st = browserops.browser_status()
        state = "connected" if st.get("available") else "not_configured"
        return _surface("browser_automation", state, str(st.get("detail", ""))[:300])

    def _email():
        from config import CONFIG

        configured = bool(CONFIG.email_read_configured or CONFIG.email_send_configured)
        return _surface("email_imap_smtp", "configured" if configured else "not_configured",
                        "IMAP/SMTP adapter configured." if configured else
                        "No IMAP/SMTP configured (JARVIS_IMAP_*/JARVIS_SMTP_*); Gmail works via google_apps once authorised.")

    def _hooks():
        hooks = hook_list()
        return _surface("webhooks_inbound", "configured" if hooks["count"] else "not_configured",
                        f"{hooks['count']} inbound webhook(s) configured: "
                        f"{', '.join(h['name'] for h in hooks['hooks'][:8]) or 'none (data/hooks.json)'}. "
                        "IoT buttons/HA automations can POST events JARVIS records as notifications.")

    def _voice():
        import voice

        st = voice.wakeword_status()
        state = "configured" if st.get("available") else "not_configured"
        return _surface("server_wakeword", state,
                        f"library={st.get('library')} models_present={st.get('models_present')} "
                        f"model={st.get('model')} (browser wake word works regardless in Chromium).")

    def _web():
        from config import CONFIG

        configured = bool(getattr(CONFIG, "searxng_url", "") or getattr(CONFIG, "brave_api_key", ""))
        return _surface("web_search", "configured" if configured else "not_configured",
                        "Search provider configured." if configured else
                        "No search provider (JARVIS_SEARXNG_URL or BRAVE_SEARCH_API_KEY) — search fails plainly, never invents sources.")

    def _social(platform_name: str, surface: str):
        def _run():
            import social

            st = social.platform_status(platform_name)
            state = "connected" if st["authorised"] else (
                "configured" if st["client_configured"] else "not_configured")
            return _surface(surface, state, st["detail"][:300])
        return _run

    def _reverse():
        import reverseeng

        st = reverseeng.status()
        rae, rea = st["rae"], st["rea"]
        detail = (f"RAE (website→API client): {'installed' if rae['installed'] else 'not installed'} · "
                  f"REA (MCP evidence): Node {rea['node_version'] or 'absent'} "
                  f"{'supported' if rea['node_supported'] else 'needs upgrade'} · "
                  + ("; ".join(st["steps"]) or "both ready — see docs/REVERSE_ENGINEERING.md"))
        return _surface("reverse_engineering",
                        "configured" if st["configured"] else "not_configured",
                        detail[:400])

    def _extstack():
        import extstack

        st = extstack.status()
        ready = [k for k, v in st["items"].items() if v["state"] == "configured"]
        detail = (f"{st['ready_count']}/{st['total']} ready: {', '.join(ready) or 'none'}"
                  " · n8n/Postiz/Mixpost sidecars + MCP control servers — "
                  "docs/EXTERNAL_STACK.md")
        return _surface("external_stack",
                        "configured" if st["configured"] else "not_configured",
                        detail[:400])

    def _persistence():
        import persistence

        st = persistence.status()
        backups = st["backups"]
        integrity = st["database"]["integrity"]
        memory_rows = sum(st["memory_rows"].get(k, 0)
                          for k in ("memories", "messages", "projects", "sentinel_events"))
        detail = (f"DB integrity={integrity} · journal={st['database']['journal_mode']} · "
                  f"{backups['count']} backup(s), latest age "
                  f"{backups['latest_age_hours']}h (daily auto, keep {backups['retention_keep']}) · "
                  f"{st['memory_rows'].get('pending_approvals', 0)} approval(s) awaiting Sir · "
                  f"{memory_rows} memory/message/project rows preserved")
        return _surface("persistence", "configured" if integrity == "ok" else "not_configured",
                        detail[:400])

    def _idea_hunter():
        import ideabrowser

        stored = ideabrowser.list_ideas(500)
        latest = stored["ideas"][0]["last_seen_at"] if stored["ideas"] else ""
        detail = (f"{stored['count']} harvested idea(s), {stored['pursuable']} pursue-bar — "
                  f"latest hunt {latest or 'never'}. Daily public-page harvest into the "
                  "Wealth Engine; docs/IDEA_HUNTER.md")
        return _surface("idea_hunter",
                        "configured" if stored["count"] else "not_configured",
                        detail[:400])

    def _ops_engine():
        import ops

        state = ops._state_get() or {}
        sent = ops.reports_sent(limit=500)
        sent_count = sum(1 for r in sent if r.get("status") == "sent")
        pending = len(ops.pending_sync_entries())
        detail = (f"{sent_count} daily report(s) sent, mode {state.get('mode') or 'unknown'}, "
                  f"last sync {state.get('last_sync_at') or 'never'}, {pending} offline "
                  "activit(ies) queued. Operations Command: central register, 07:00/19:00 "
                  "WAT reports, offline sync; docs/OPERATIONS.md")
        return _surface("ops_engine",
                        "configured" if (sent_count or state) else "not_configured",
                        detail[:400])

    for name, fn in (("home_assistant", _ha), ("google_apps", _google),
                     ("microsoft_apps", _microsoft), ("android_phone", _phone),
                     ("paired_node", _node), ("mqtt_iot", _mqtt),
                     ("mcp_servers", _mcp), ("browser_automation", _browser),
                     ("email_imap_smtp", _email), ("webhooks_inbound", _hooks),
                     ("server_wakeword", _voice), ("web_search", _web),
                     ("linkedin", _social("linkedin", "linkedin")),
                     ("x_twitter", _social("x", "x_twitter")),
                     ("meta_fb_instagram", _social("meta", "meta_fb_instagram")),
                     ("youtube", _social("youtube", "youtube")),
                     ("tiktok", _social("tiktok", "tiktok")),
                     ("reverse_engineering", _reverse),
                     ("external_stack", _extstack),
                     ("persistence", _persistence),
                     ("idea_hunter", _idea_hunter), ("ops_engine", _ops_engine)):
        add(name, fn)

    counts: dict[str, int] = {}
    for surface in surfaces:
        counts[surface["state"]] = counts.get(surface["state"], 0) + 1
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "surfaces": surfaces,
        "summary": counts,
        "rule": "States: connected = live proof/authorised; configured = credentials exist, "
                "reachability unproven (or proof costs a spawn/connect); not_configured = "
                "setup step named in detail. The report never invents a connection.",
    }
