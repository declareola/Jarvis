# Connectivity — external apps, home appliances & IoT devices

JARVIS reaches the outside world through **verified surfaces**, each
reporting its true state. Ask JARVIS *"connectivity report"* (or open
Mission Control → Devices & OS Control) any time for the live picture:

- **connected** — live proof (authorised client / responding device)
- **configured** — credentials exist; reachability not yet proven
- **not_configured** — setup step named in the report

## Surface matrix

| Surface | Protocol | JARVIS tools | Approval | Setup (once) |
|---|---|---|---|---|
| **Home Assistant** | REST (`home.py`) | `home_status`, `list_home_entities`, `get_home_entity`, `home_services`, `call_home_service` | reads free; service calls gated | URL + long-lived token (below) |
| **Google Workspace** | OAuth2 REST (`appsync.py`) | `google_status`, `gmail_*`, `gcal_*`, `gdrive_*`, `gsheets_*` | reads free; writes gated | `docs/APP_INTEGRATIONS.md` |
| **Microsoft 365** | OAuth2 Graph (`appsync.py`) | `microsoft_status`, `outlook_list`, `onedrive_list` | reads free | `docs/APP_INTEGRATIONS.md` |
| **Social: LinkedIn · X · FB/IG · YouTube · TikTok** | Official APIs (`social.py`) | `social_status` + per-platform CRUD (reads free; posts/uploads/deletes gated) | writes gated | `docs/SOCIAL.md` |
| **Reverse engineering: RAE + REA** | External MIT tools (`reverseeng.py` doctor; REA via MCP bridge) | `reverse_engineering_status` (L1); REA as `mcp__rea__*`; RAE capture sessions on Sir's PC → reviewed connectors | status free; RAE/REA runs are Sir-initiated local processes | `docs/REVERSE_ENGINEERING.md` |
| **External stack: n8n · Postiz · Mixpost · MCP control** | Sir-run sidecars + MCP servers (`extstack.py` doctor/connectors) | `external_stack_status`, `postiz_integrations` (L1); gated `n8n_trigger`, `postiz_publish`; Playwright/mobile/computer-use/ha-mcp via MCP bridge | writes gated | `docs/EXTERNAL_STACK.md` |
| **Android phone** | ADB (`oscontrol.py`) | `phone_status/doctor/info/shell/tap/swipe/keyevent/launch_app/screenshot` | status free; actions gated | `docs/OS_CONTROL.md` (adb auto-downloads) |
| **Paired PC/phone node** | Token HTTP (`node_agent.py`) | `node_status`, `node_run` | run gated | `docs/OS_CONTROL.md` |
| **MQTT brokers/devices** | MQTT 3.1.1 QoS0 (`connectivity.py`) | `mqtt_status`, `mqtt_publish` | publish gated | broker host/port (below) |
| **Any REST API / smart device** | HTTP(S) (`connectivity.py`) | `http_request` | always gated | nothing — per-call approval shows the exact call |
| **MCP servers** | Model Context Protocol stdio (`mcp_bridge.py`) | discovered tools (`mcp__<server>__<tool>`) | read-only direct; rest gated | `data/mcp_servers.json` (`mcp_servers.example.json`) |
| **Web apps / browser** | Playwright Chromium (`browserops.py`) | `browser_status/snapshot/interact/screenshot` | interact gated | `python -m playwright install chromium` |
| **Inbound webhooks (IoT → JARVIS)** | HTTP POST (`/api/hooks/<name>`) | `hook_list` (+ notifications) | per-hook token | `data/hooks.json` (below) |
| **Email (IMAP/SMTP)** | IMAP/SMTP adapter | email tools | send gated | `JARVIS_IMAP_*` / `JARVIS_SMTP_*` in `.env` |
| **Web search / feeds** | SearXNG or Brave | search + news tools | free (reads) | `JARVIS_SEARXNG_URL` or `BRAVE_SEARCH_API_KEY` |
| **Server wake word** | openWakeWord (`voice.py`) | `voice_status`, `download_wake_models` (gated) | download gated | optional; browser wake word works without it |

## Home Assistant (lights, climate, sensors, locks…)

1. In Home Assistant: **Profile → Long-Lived Access Tokens → Create**.
2. Configure JARVIS — env in `.env`:
   `JARVIS_HOMEASSISTANT_URL=http://homeassistant.local:8123` and
   `JARVIS_HOMEASSISTANT_TOKEN=<token>`,
   **or** file `data/homeassistant.json`:
   `{"url": "http://…", "token": "…"}` (0600, gitignored).
3. Ask JARVIS: *"home status"*, *"list home entities"* filtered by
   domain (`light`, `sensor`, `climate`…), *"what is
   sensor.kitchen_temperature?"*
4. Act (approval shows the exact call): *"turn on light.kitchen"* →
   `call_home_service` with domain `light`, service `turn_on`.

Home Assistant then bridges Zigbee/Z-Wave/Matter/Thread and hundreds of
brands into JARVIS through one token.

## MQTT (direct topics — Tasmota, ESP32/ESP8266, sensors)

Any broker works (Mosquitto, EMQX, Home Assistant's MQTT integration):

- Env: `JARVIS_MQTT_HOST`, `JARVIS_MQTT_PORT` (1883 default),
  `JARVIS_MQTT_USERNAME`, `JARVIS_MQTT_PASSWORD`, `JARVIS_MQTT_CLIENT_ID`
- or `data/mqtt.json`: `{"host": "…", "port": 1883, "username": "…", "password": "…"}`
- Publish (approval-gated, broker CONNACK-verified):
  *"publish 'ON' to home/kitchen/light/set"* → `mqtt_publish`.
- Devices publishing topics (telemetry) reach JARVIS via the webhook
  bridge below or a small MQTT→HTTP forwarder; JARVIS records events as
  notifications and can react in chat/workflows.

## Inbound webhooks (device buttons & HA automations → JARVIS)

1. Create `data/hooks.json` (0600, gitignored):
   ```json
   {"doorbell": {"token": "<long-random>", "description": "Front door button"}}
   ```
2. Device/HA automation POSTs:
   `POST http://<jarvis-host>:8000/api/hooks/doorbell`
   header `X-Hook-Token: <token>`, body = any short text/JSON.
3. JARVIS records a notification (visible in Briefing/Notifications);
   payloads matching secret patterns are withheld, never stored.
   Wrong token → 403, nothing recorded. Ask JARVIS *"hook list"* to see
   configured hooks (tokens never shown).

## Generic HTTP connector (any other API/device)

`http_request` calls Shelly, Tasmota, ESPHome REST, Pi-hole, routers,
custom APIs — Sir approves the exact method/URL/headers/body first.
Guards: http/https only, no URL-embedded credentials, cloud-metadata
endpoints refused, 20s timeout, 200KB caps both ways. Non-2xx returns
as data (`ok:false` + body) so device errors are visible, never invented.

## MCP servers (extend JARVIS with any MCP tooling)

Copy `mcp_servers.example.json` to `data/mcp_servers.json`, configuring
local stdio servers (filesystem, GitHub, databases, vendor tools…).
JARVIS discovers their tools as `mcp__<server>__<tool>`; read-only
tools run directly, everything else goes through Sir's approval.

## Honest limits

- A surface with no credentials reports `not_configured` with its setup
  step — JARVIS never claims a connection it cannot prove.
- LAN IoT control assumes JARVIS and devices share a network (or VPN);
  JARVIS does not port-forward or punch holes.
- iOS cannot be ADB-controlled (Apple forbids it); on-device apps are
  reached via OS control on Android/PC, APIs, browser, or webhooks.
