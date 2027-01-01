# External Stack — n8n · Postiz · Mixpost · Computer/Phone MCP · HA · Voice · Xiaozhi

Sir's chosen open-source stack, integrated JARVIS-style: **doctors
that never fake readiness, scaffolded configs, MCP bridge entries,
and approval-gated connectors.** Ask JARVIS *"external stack status"*
or read the connectivity report's `external_stack` surface.
`scripts/setup_os_control.py --install` scaffolds `data/n8n.json`,
`data/postiz.json`, `data/mixpost.json` (PASTE_ = unconfigured) and
runs the automatable installs (`--no-external-stack` skips).

## The stack at a glance

| Component | Role | How JARVIS uses it | Install on Sir's PC |
|---|---|---|---|
| **n8n** (n8n-io/n8n) | Workflow/AI-agent orchestrator, 400+ nodes, webhooks | `n8n_trigger` gated tool → Sir's webhook workflows; config `data/n8n.json` / `JARVIS_N8N_BASE_URL` (+ optional `X-Jarvis-Secret`) | Docker `n8nio/n8n` (setup pulls the image when Docker exists) or `npm i -g n8n`; port 5678 |
| **Postiz** (gitroomhq/postiz-app, **AGPL**) | Multi-platform social scheduling (LinkedIn, X, FB, IG, YouTube, TikTok, Reddit, Threads, Bluesky, Mastodon…) | Sidecar over its **public API v1**: `postiz_integrations` (L1), `postiz_publish` (gated). Base `https://api.postiz.com/public/v1` (cloud) or self-host `:4007/public/v1`; header `Authorization: <api-key>` | Self-host compose (`ghcr.io/gitroomhq/postiz-app` + Postgres/Redis) or Postiz Cloud; key → `data/postiz.json`. AGPL note: JARVIS talks to it over HTTP as a separate service — no AGPL code is linked into JARVIS |
| **Mixpost** (inovector/mixpost) | PHP/Laravel social manager | Doctor + config scaffold (`data/mixpost.json`); publish via its own UI/API | PHP 8.2+ host, `composer create-project inovector/mixpost`. **Lite limits:** API-restricted, LinkedIn/Instagram need Mixpost **Pro** one-time licence — prefer Postiz for those |
| **Open Computer Use** (QwenLM) | Desktop MCP via OS accessibility APIs (Win/macOS/Linux X11) | MCP entry `computer-use` in the example config (absolute node + built `packages/node-repl/dist/index.js`); bridge approval-gates actions | **Build-from-source:** upstream 0.28 is a dev snapshot, packages not yet on npm. Setup builds `tools/open-computer-use` when git + Node≥22 + pnpm + Rust exist (clone, `corepack pnpm install`, `npm run build`, `build:native`, `stage:uniffi`) |
| **Ari VoiceCommand** (DO0OG) | Windows voice assistant: wake word, local STT/TTS, confirmation prompts, MCP | Independent Windows app; JARVIS voice path doesn't depend on it | Latest Windows release from its GitHub page |
| **mobile-mcp** (mobile-next) | Android/iOS MCP: accessibility-tree snapshots, tap/swipe/launch | MCP entry `mobile-mcp` (`npx @mobilenext/mobile-mcp@latest`); Android uses JARVIS's adb pairing | npx (setup warms the cache); iOS local needs Xcode/macOS, otherwise Mobile Next Cloud |
| **Playwright MCP** (microsoft) | Structured accessibility-tree browsing/automation | Already in `mcp_servers.example.json`; bridge gates action tools | `npx @playwright/mcp@latest` (setup warms cache; browser binaries download on first run) |
| **Home Assistant Core** | Smart-home hub (Zigbee/Matter/Tuya/cameras…) | Existing direct API (`home.py`) — the doctor reports its configured state | HAOS image or `homeassistant/home-assistant:stable` container; long-lived token → `data/homeassistant.json` |
| **ha-mcp** (homeassistant-ai) | HA entities/services as MCP tools (`uvx ha-mcp`) | Optional MCP entry (env from `data/homeassistant.json`); mainly for non-JARVIS MCP clients | `uvx ha-mcp` or `pip install ha-mcp` |
| **openWakeWord + faster-whisper** | Offline "Hey JARVIS" + local STT | Doctor detects the pip packages; wake models via JARVIS's gated download tool | `pip install openwakeword faster-whisper` into JARVIS's venv on Sir's PC (multi-GB — guided, not silent) |
| **Xiaozhi ESP32** (78) | Physical ESP32 voice satellite | Doctor always says `hardware_required` until Sir has a board | Flash upstream firmware onto an ESP32-S3 board with speaker/mic; then point it at the hub |

## JARVIS-side wiring (what's live in code)

- **`extstack.py`** — registry of all 12 components, `status()` doctor,
  config loaders (env > `data/*.json`, PASTE_ rejected), n8n webhook
  and Postiz API connectors over the governed `connectivity.http_request`.
- **Tools:** `external_stack_status` + `postiz_integrations` (L1);
  `n8n_trigger` + `postiz_publish` (approval-gated, secret-screened).
  API keys travel as headers only and never appear in results/logs.
- **Postiz publish shape** follows their public API v1: `type` now/
  schedule, per-integration `value[]` content + `settings.__type`
  per provider (`x`, `linkedin`, `instagram`, `youtube`, `tiktok`…).
  Create-post rate limit: 90/hour/instance by default.
- **MCP entries** ship in `mcp_servers.example.json`: `playwright`,
  `mobile-mcp`, `computer-use`, `ha-mcp` (+ `rea`, `fetch`,
  `filesystem`, `github`). Scaffold copies create-if-absent to
  `data/mcp_servers.json`; fix the computer-use absolute paths after
  the source build.

## Honest boundaries

- Sidecars are **Sir-run services**: JARVIS reports "configured"
  only when credentials/tools are actually present on his machine.
  `--install` automates what's safe (config scaffolds, image pull,
  npx/uvx warm-ups, source build when the toolchain exists) and
  prints guided steps for the rest — database-backed services are
  never spun up silently with invented settings.
- Mixpost Lite vs Pro and Postiz Cloud-vs-self-host quotas are
  upstream commercial facts; JARVIS surfaces errors plainly.
- Computer/phone MCP servers are powerful: through the bridge their
  action tools require Sir's on-screen approval like every other
  write path, and the safety plane can refuse them in safe modes.
- Xiaozhi is hardware: no board, no satellite — the doctor says so.
