"""External stack integration: n8n, Postiz, Mixpost, computer/phone MCP
servers, Home Assistant (+ ha-mcp), local voice libs, Xiaozhi hardware.

Sir's chosen open-source stack (docs/EXTERNAL_STACK.md). JARVIS-side
pattern, identical to the rest of the system:

- Heavy services (n8n, Postiz, Mixpost, Home Assistant Core) are
  **sidecars Sir runs on his own machine** (Docker/compose); JARVIS
  connects over their APIs/webhooks. Postiz is AGPL — sidecar-over-API
  keeps JARVIS's own code independent of it.
- MCP servers (Playwright, mobile-mcp, open-computer-use, ha-mcp, REA)
  are registered in ``data/mcp_servers.json`` and exposed through the
  existing bridge (read-only free, writes approval-gated).
- This module is the honest doctor + the two write connectors
  (``n8n_trigger`` webhook POST, Postiz publish) which execute only
  through approval-gated tools. Configs live in ``data/*.json``
  (0600, PASTE_ placeholders = unconfigured) or JARVIS_* env vars.
  API keys are sent as headers and never appear in results.
- ``ensure_extstack`` runs ONLY from ``setup_os_control.py --install``
  (Sir explicitly ran it): light, automatable installs (npx/uvx cache
  warm-ups, docker pull for n8n, open-computer-use source build when
  its toolchain is present). Everything else degrades to plain
  guided steps — never a fake "installed".
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

POSTIZ_CLOUD_BASE = "https://api.postiz.com/public/v1"
N8N_DOCKER_IMAGE = "n8nio/n8n:latest"
POSTIZ_DOCKER_IMAGE = "ghcr.io/gitroomhq/postiz-app"

REPOS = {
    "n8n": "https://github.com/n8n-io/n8n",
    "postiz": "https://github.com/gitroomhq/postiz-app",
    "mixpost": "https://github.com/inovector/mixpost",
    "open_computer_use": "https://github.com/QwenLM/open-computer-use",
    "ari_voicecommand": "https://github.com/DO0OG/Ari-VoiceCommand",
    "mobile_mcp": "https://github.com/mobile-next/mobile-mcp",
    "playwright_mcp": "https://github.com/microsoft/playwright-mcp",
    "home_assistant": "https://github.com/home-assistant/core",
    "ha_mcp": "https://github.com/homeassistant-ai/ha-mcp",
    "openwakeword": "https://github.com/dscripka/openWakeWord",
    "faster_whisper": "https://github.com/SYSTRAN/faster-whisper",
    "xiaozhi_esp32": "https://github.com/78/xiaozhi-esp32",
}


class ExtStackError(Exception):
    pass


def _which(name: str) -> str | None:
    return shutil.which(name)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.startswith("PASTE_") or text.startswith("REPLACE_") else text


def _file_config(name: str) -> dict[str, Any]:
    try:
        from config import CONFIG

        path = Path(CONFIG.data_dir) / name
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return {k: _clean(v) for k, v in data.items() if k != "_instructions"}
    except Exception:  # noqa: BLE001 - doctor must fail plain, not crash
        pass
    return {}


def n8n_config() -> dict[str, str]:
    base = _clean(os.environ.get("JARVIS_N8N_BASE_URL"))
    secret = _clean(os.environ.get("JARVIS_N8N_WEBHOOK_SECRET"))
    if base:
        return {"base_url": base.rstrip("/"), "webhook_secret": secret, "source": "environment"}
    cfg = _file_config("n8n.json")
    return {"base_url": cfg.get("base_url", "").rstrip("/"),
            "webhook_secret": cfg.get("webhook_secret", ""),
            "source": "data/n8n.json" if cfg.get("base_url") else "none"}


def postiz_config() -> dict[str, str]:
    base = _clean(os.environ.get("JARVIS_POSTIZ_BASE_URL"))
    key = _clean(os.environ.get("JARVIS_POSTIZ_API_KEY"))
    if key:
        return {"base_url": (base or POSTIZ_CLOUD_BASE).rstrip("/"), "api_key": key,
                "source": "environment"}
    cfg = _file_config("postiz.json")
    if cfg.get("api_key"):
        return {"base_url": (cfg.get("base_url") or POSTIZ_CLOUD_BASE).rstrip("/"),
                "api_key": cfg["api_key"], "source": "data/postiz.json"}
    return {"base_url": "", "api_key": "", "source": "none"}


def mixpost_config() -> dict[str, str]:
    base = _clean(os.environ.get("JARVIS_MIXPOST_BASE_URL"))
    key = _clean(os.environ.get("JARVIS_MIXPOST_API_KEY"))
    if key:
        return {"base_url": base.rstrip("/"), "api_key": key, "source": "environment"}
    cfg = _file_config("mixpost.json")
    if cfg.get("api_key"):
        return {"base_url": cfg.get("base_url", "").rstrip("/"), "api_key": cfg["api_key"],
                "source": "data/mixpost.json"}
    return {"base_url": "", "api_key": "", "source": "none"}


def _http(method: str, url: str, headers: dict[str, str] | None = None,
          body: str | None = None) -> dict[str, Any]:
    import connectivity

    try:
        return connectivity.http_request(method, url, headers=headers, body=body)
    except connectivity.ConnectivityError as exc:
        raise ExtStackError(str(exc)) from exc


# ---- n8n (workflow webhooks) ----

def n8n_trigger(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """POST to one of Sir's n8n webhook workflows. Tool-gated upstream."""
    cfg = n8n_config()
    if not cfg["base_url"]:
        raise ExtStackError(
            "n8n is not configured — set JARVIS_N8N_BASE_URL or paste base_url into "
            "data/n8n.json (scaffolded by setup --install). Guide: docs/EXTERNAL_STACK.md.")
    clean_path = re.sub(r"[^A-Za-z0-9_\-/]", "", path or "").strip("/")
    if not clean_path:
        raise ExtStackError("n8n_trigger needs a workflow webhook path (e.g. 'jarvis-notify').")
    headers = {"Content-Type": "application/json"}
    if cfg["webhook_secret"]:
        headers["X-Jarvis-Secret"] = cfg["webhook_secret"]
    result = _http("POST", f"{cfg['base_url']}/webhook/{clean_path}", headers=headers,
                   body=json.dumps(payload or {}))
    return {"workflow": clean_path, "status": result["status"], "ok": result["ok"],
            "response": (result.get("body") or "")[:2000]}


# ---- Postiz (public API v1; sidecar, AGPL upstream) ----

def _postiz_headers() -> tuple[dict[str, str], dict[str, str]]:
    cfg = postiz_config()
    if not cfg["api_key"]:
        raise ExtStackError(
            "Postiz is not configured — set JARVIS_POSTIZ_API_KEY or paste api_key into "
            "data/postiz.json (Postiz → Settings → API). Guide: docs/EXTERNAL_STACK.md.")
    return {"Authorization": cfg["api_key"], "Content-Type": "application/json"}, cfg


def postiz_integrations() -> dict[str, Any]:
    """Connected channels (Sir's own accounts inside Postiz). Keys never echoed."""
    headers, cfg = _postiz_headers()
    result = _http("GET", f"{cfg['base_url']}/integrations", headers=headers)
    if not result["ok"]:
        raise ExtStackError(f"Postiz integrations failed (HTTP {result['status']}): "
                            f"{(result.get('body') or '')[:300]}")
    try:
        data = json.loads(result.get("body") or "null")
    except json.JSONDecodeError as exc:
        raise ExtStackError("Postiz integrations returned non-JSON — check base_url.") from exc
    items = data if isinstance(data, list) else data.get("data") or data.get("integrations") or []
    channels = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            channels.append({"id": item.get("id", ""),
                             "name": item.get("name") or item.get("identifier") or "",
                             "provider": item.get("provider") or item.get("type") or ""})
    return {"count": len(channels), "channels": channels,
            "note": "API key is sent as a header only and never appears in results."}


def postiz_publish(integration_id: str, content: str, settings_type: str = "",
                   settings: dict[str, Any] | None = None, images: list[str] | None = None,
                   when: str = "now", date: str = "") -> dict[str, Any]:
    """Create a Postiz post (now/schedule) per the public API v1 shape.

    Note Postiz's create-post rate limit (90/hour/instance default) —
    one JARVIS call = one request, batch inside Postiz if needed."""
    headers, cfg = _postiz_headers()
    if not (integration_id or "").strip():
        raise ExtStackError("postiz_publish needs integration_id (see postiz_integrations).")
    if not (content or "").strip():
        raise ExtStackError("postiz_publish needs non-empty content.")
    if when not in ("now", "schedule"):
        raise ExtStackError("when must be 'now' or 'schedule'.")
    if when == "schedule" and not date:
        raise ExtStackError("Scheduling needs an ISO date (e.g. 2027-01-01T10:00:00.000Z).")
    provider_settings: dict[str, Any] = {"__type": settings_type or ""}
    provider_settings.update(settings or {})
    payload = {
        "type": when,
        "date": date or "2027-01-01T10:00:00.000Z",
        "shortLink": False,
        "tags": [],
        "posts": [{
            "integration": {"id": integration_id},
            "value": [{"content": content, "image": list(images or [])}],
            "settings": provider_settings,
        }],
    }
    result = _http("POST", f"{cfg['base_url']}/posts", headers=headers,
                   body=json.dumps(payload))
    if not result["ok"]:
        raise ExtStackError(f"Postiz publish failed (HTTP {result['status']}): "
                            f"{(result.get('body') or '')[:400]}")
    return {"integration_id": integration_id, "when": when, "status": result["status"],
            "response": (result.get("body") or "")[:2000]}


# ---- Doctor ----

def _open_computer_use_root(which: Callable[[str], str | None], root: Path) -> Path:
    return Path(root) / "tools" / "open-computer-use"


def _ocu_built(root: Path) -> bool:
    return (_open_computer_use_root(_which, root)
            / "packages" / "node-repl" / "dist" / "index.js").exists()


def computer_use_mcp_entry(root: Path | None = None) -> dict[str, Any]:
    root = root or _repo_root()
    node = _which("node") or "/absolute/path/to/node"
    script = (_open_computer_use_root(_which, root)
              / "packages" / "node-repl" / "dist" / "index.js")
    return {
        "name": "computer-use",
        "command": node,
        "args": [str(script)],
        "_comment": ("Open Computer Use (QwenLM) desktop MCP — accessibility-API control. "
                     "Build from source first (setup --install does so when Node>=22, pnpm "
                     "and Rust are present; upstream 0.28 is a dev snapshot, packages not "
                     "yet on npm). Browser Use additionally needs its Chrome extension."),
    }


def mobile_mcp_entry() -> dict[str, Any]:
    return {"name": "mobile-mcp", "command": "npx",
            "args": ["-y", "@mobilenext/mobile-mcp@latest"],
            "_comment": ("Mobile Next MCP: iOS/Android accessibility-tree control over "
                         "ADB/simulator. Android real device needs adb paired (JARVIS "
                         "phone setup); iOS needs Xcode/macOS locally or Mobile Next Cloud.")}


def ha_mcp_entry() -> dict[str, Any]:
    return {"name": "ha-mcp", "command": "uvx", "args": ["ha-mcp"],
            "env": {"HOMEASSISTANT_URL": "PASTE_HOMEASSISTANT_URL_HERE",
                    "HOMEASSISTANT_TOKEN": "PASTE_YOUR_LONG_LIVED_TOKEN_HERE"},
            "_comment": ("Home Assistant MCP (homeassistant-ai/ha-mcp, PyPI ha-mcp): "
                         "exposes HA entities/services as MCP tools. Optional — JARVIS "
                         "already talks to HA directly (home.py); this entry is for "
                         "other MCP clients. Fill env from data/homeassistant.json.")}


def status(which: Callable[[str], str | None] = _which, root: Path | None = None,
           ha_configured: bool | None = None) -> dict[str, Any]:
    """Readiness for every stack component. No network, never installs."""
    root = root or _repo_root()
    if ha_configured is None:
        try:
            from config import CONFIG

            ha_configured = bool(CONFIG.homeassistant_configured)
        except Exception:  # noqa: BLE001
            ha_configured = False
    n8n_cfg, postiz_cfg, mixpost_cfg = n8n_config(), postiz_config(), mixpost_config()
    docker, npx, uvx = which("docker"), which("npx"), which("uvx") or which("uv")
    adb = which("adb") or next(
        (str(p) for p in (root / "tools" / "platform-tools" / "adb",
                          root / "tools" / "platform-tools" / "adb.exe") if p.exists()),
        None)
    ocu_root = _open_computer_use_root(which, root)
    items: dict[str, dict[str, Any]] = {
        "n8n": {"label": "n8n workflow orchestrator", "repo": REPOS["n8n"],
                "state": "configured" if n8n_cfg["base_url"] else "not_configured",
                "detail": (f"base_url={n8n_cfg['base_url']} (source {n8n_cfg['source']}); "
                           "JARVIS triggers workflows via gated n8n_trigger webhooks."
                           if n8n_cfg["base_url"] else
                           "Set JARVIS_N8N_BASE_URL or data/n8n.json base_url after starting "
                           "n8n (Docker: n8nio/n8n)."),
                "install_hint": f"docker pull {N8N_DOCKER_IMAGE} && docker run -p 5678:5678 {N8N_DOCKER_IMAGE}"},
        "postiz": {"label": "Postiz social manager (AGPL sidecar)", "repo": REPOS["postiz"],
                   "state": "configured" if postiz_cfg["api_key"] else "not_configured",
                   "detail": ("API key present (source %s); JARVIS uses /public/v1 posts + "
                              "integrations." % postiz_cfg["source"] if postiz_cfg["api_key"] else
                              "Self-host via its compose (ghcr.io/gitroomhq/postiz-app, "
                              "port 4007) or Postiz Cloud; paste the API key into "
                              "data/postiz.json."),
                   "install_hint": "docker compose from gitroomhq/postiz-app (see docs/EXTERNAL_STACK.md)"},
        "mixpost": {"label": "Mixpost social manager (PHP/Laravel; API may need Pro)", "repo": REPOS["mixpost"],
                    "state": "configured" if mixpost_cfg["api_key"] else "not_configured",
                    "detail": ("API key present (source %s). Lite edition API limits apply; "
                               "LinkedIn/Instagram need Mixpost Pro."
                               % mixpost_cfg["source"] if mixpost_cfg["api_key"] else
                               "Needs a PHP host (composer install from inovector/mixpost); "
                               "paste base_url + api_key into data/mixpost.json."),
                    "install_hint": "composer create-project inovector/mixpost (PHP 8.2+ host)"},
        "open_computer_use": {"label": "Open Computer Use (desktop MCP, build-from-source)",
                              "repo": REPOS["open_computer_use"],
                              "state": "configured" if _ocu_built(root) else "not_configured",
                              "detail": ("Built MCP server present at tools/open-computer-use."
                                         if _ocu_built(root) else
                                         "Upstream 0.28 is a dev snapshot (packages not on npm): "
                                         "setup --install builds it when Node>=22 + pnpm + Rust exist."),
                              "install_hint": "git clone QwenLM/open-computer-use && corepack pnpm install && npm run build && npm run build:native"},
        "ari_voicecommand": {"label": "Ari VoiceCommand (Windows voice assistant)", "repo": REPOS["ari_voicecommand"],
                             "state": "not_configured",
                             "detail": "Windows desktop app (wake word, local STT/TTS, MCP). Install from its GitHub releases on Sir's Windows PC; JARVIS's own voice path does not depend on it.",
                             "install_hint": "Download the latest Windows release from DO0OG/Ari-VoiceCommand"},
        "mobile_mcp": {"label": "mobile-mcp (Android/iOS MCP)", "repo": REPOS["mobile_mcp"],
                       "state": "configured" if (npx and adb) else "not_configured",
                       "detail": (f"npx={'yes' if npx else 'no'}, adb={'yes' if adb else 'no'} — "
                                  "registered in the MCP example; Android needs the paired phone."
                                  if (npx and adb) else
                                  "Needs npx (Node) + adb (JARVIS auto-setup provides adb)."),
                       "install_hint": "npx -y @mobilenext/mobile-mcp@latest (runs via MCP config)"},
        "playwright_mcp": {"label": "Playwright MCP (Microsoft)", "repo": REPOS["playwright_mcp"],
                           "state": "configured" if npx else "not_configured",
                           "detail": ("Ready via npx; already in mcp_servers.example.json — "
                                      "accessibility-tree browsing, writes approval-gated."
                                      if npx else "Needs npx (Node.js)."),
                           "install_hint": "npx -y @playwright/mcp@latest (runs via MCP config)"},
        "home_assistant": {"label": "Home Assistant Core (hub)", "repo": REPOS["home_assistant"],
                           "state": "configured" if ha_configured else "not_configured",
                           "detail": ("HA credentials present — JARVIS home.py talks to it directly."
                                      if ha_configured else
                                      "Install HAOS/Container on Sir's hub machine, create a "
                                      "long-lived token -> data/homeassistant.json."),
                           "install_hint": "Home Assistant OS image or docker homeassistant/home-assistant:stable"},
        "ha_mcp": {"label": "ha-mcp (Home Assistant MCP)", "repo": REPOS["ha_mcp"],
                   "state": "configured" if (uvx and ha_configured) else "not_configured",
                   "detail": ("uvx present and HA token configured — entry in the MCP example."
                              if (uvx and ha_configured) else
                              "Optional (JARVIS already uses the HA API directly). Needs uv/uvx "
                              "+ HA token; run via uvx ha-mcp."),
                   "install_hint": "uvx ha-mcp (env HOMEASSISTANT_URL/TOKEN) or pip install ha-mcp"},
        "openwakeword": {"label": "openWakeWord (offline wake word)", "repo": REPOS["openwakeword"],
                         "state": "configured" if importlib.util.find_spec("openwakeword") else "not_configured",
                         "detail": ("Python package present in this interpreter."
                                    if importlib.util.find_spec("openwakeword") else
                                    "pip package not in JARVIS venv; models download via the "
                                    "gated wake-model tool on Sir's PC."),
                         "install_hint": "pip install openwakeword (then gated wake-model download)"},
        "faster_whisper": {"label": "faster-whisper (local STT)", "repo": REPOS["faster_whisper"],
                           "state": "configured" if importlib.util.find_spec("faster_whisper") else "not_configured",
                           "detail": ("Python package present in this interpreter."
                                      if importlib.util.find_spec("faster_whisper") else
                                      "Not in JARVIS venv — voice STT stays browser/server paths until installed on Sir's PC."),
                           "install_hint": "pip install faster-whisper"},
        "xiaozhi_esp32": {"label": "Xiaozhi ESP32 (physical voice satellite)", "repo": REPOS["xiaozhi_esp32"],
                          "state": "hardware_required",
                          "detail": "Needs a physical ESP32-S3 board + speaker/mic; flash firmware per upstream, then it talks MCP/WebSocket to the hub. JARVIS never claims it exists without hardware.",
                          "install_hint": "Flash xiaozhi-esp32 firmware onto the ESP32 board (docs/EXTERNAL_STACK.md)"},
    }
    ready = sum(1 for i in items.values() if i["state"] == "configured")
    steps = [f"{key}: {item['install_hint']}" for key, item in items.items()
             if item["state"] == "not_configured"]
    return {"items": items, "ready_count": ready, "total": len(items),
            "configured": ready > 0, "steps": steps,
            "guide": "docs/EXTERNAL_STACK.md",
            "rule": ("Readiness only. 'configured' = JARVIS can reach/use it with present "
                     "credentials/tools; services are Sir-run sidecars, MCP servers spawn "
                     "on demand. Hardware items never report configured.")}


def install_plan(which: Callable[[str], str | None] = _which, root: Path | None = None) -> list[dict[str, Any]]:
    st = status(which, root=root)
    plan = []
    for key, item in st["items"].items():
        plan.append({"component": key, "present": item["state"] == "configured",
                     "action": "already usable" if item["state"] == "configured" else item["install_hint"]})
    return plan


def ensure_extstack(which: Callable[[str], str | None] = _which,
                    runner: Callable[..., Any] = subprocess.run,
                    root: Path | None = None) -> dict[str, Any]:
    """Automatable installs only, from setup --install. Advisory: failures
    are reported plainly and never raise. Heavy DB-backed services
    (Postiz/Mixpost/HA) are guided, not spun up silently."""
    root = root or _repo_root()
    actions: list[str] = []
    failures: list[str] = []

    def _run(cmd: list[str], timeout: int = 300, label: str = "") -> bool:
        try:
            proc = runner(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            failures.append(f"{label or cmd[0]} failed ({exc.__class__.__name__})")
            return False
        if proc.returncode == 0:
            actions.append(f"{label}: {' '.join(cmd[:3])}… ok")
            return True
        failures.append(f"{label or cmd[0]} failed (rc={proc.returncode}): "
                        f"{(proc.stderr or proc.stdout or '')[-200:]}")
        return False

    npx = which("npx")
    if npx:
        _run([npx, "-y", "@playwright/mcp@latest", "--help"], label="playwright-mcp warm-up")
        _run([npx, "-y", "@mobilenext/mobile-mcp@latest", "--help"], label="mobile-mcp warm-up")
    else:
        actions.append("npx warm-ups skipped: Node/npm not found (install Node.js first)")

    uvx = which("uvx") or which("uv")
    if uvx:
        _run([uvx, "ha-mcp", "--help"] if which("uvx") else [uvx, "tool", "run", "ha-mcp", "--help"],
             label="ha-mcp warm-up")
    else:
        actions.append("ha-mcp warm-up skipped: uv/uvx not found (optional — JARVIS uses the HA API directly)")

    docker = which("docker")
    if docker:
        _run([docker, "pull", N8N_DOCKER_IMAGE], timeout=900, label="n8n image pull")
        actions.append("Postiz: guided compose install (needs Postgres/Redis) — docs/EXTERNAL_STACK.md")
    else:
        actions.append("Heavy services guided (no Docker): n8n via npm/Docker Desktop, "
                       "Postiz/Mixpost/HA via their compose/installers — docs/EXTERNAL_STACK.md")

    ocu = _open_computer_use_root(which, root)
    if _ocu_built(root):
        actions.append("open-computer-use already built (tools/open-computer-use)")
    elif which("git") and which("node") and which("pnpm") and which("cargo"):
        tools_dir = root / "tools"
        tools_dir.mkdir(parents=True, exist_ok=True)
        if _run([which("git") or "git", "clone", "--depth", "1", REPOS["open_computer_use"],
                 str(ocu)], timeout=600, label="open-computer-use clone"):
            for label, cmd in (
                ("ocu pnpm install", ["corepack", "pnpm", "install", "--frozen-lockfile"]),
                ("ocu build", ["npm", "run", "build"]),
                ("ocu build:native", ["npm", "run", "build:native"]),
                ("ocu stage:uniffi", ["npm", "run", "stage:uniffi", "--workspace=@qwen-code/cua-sdk"]),
            ):
                _run(cmd, timeout=900, label=label)
    else:
        actions.append("open-computer-use skipped: needs git + Node>=22 + pnpm + Rust toolchain "
                       "(build-from-source upstream; see docs/EXTERNAL_STACK.md)")

    actions.append("Ari VoiceCommand: Windows release install on Sir's PC (guide only)")
    actions.append("openWakeWord/faster-whisper: pip installs are heavy (~GBs) — guided; "
                   "wake models download via JARVIS's gated tool")
    actions.append("Xiaozhi ESP32: physical hardware required — firmware flash guide only")
    return {"actions": actions, "failures": failures}
