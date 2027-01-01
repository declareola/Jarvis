# JARVIS OMEGA

A local-first executive chief-of-staff — chat, memory, operations, intelligence and wealth command over your own registers — built **brakes-first**: every consequential action is classified, previewed for Sir's approval, logged, and stoppable by an independent safety plane. Stark's JARVIS comes with no brakes; this one was built with them first, and it proves every figure from records (down to ITECH GROUPS NIGERIA's measured per-currency ledger — honest zero until real transactions exist).

**At a glance:** 413 tools · 29 specialists/divisions · 395-test suite · local SQLite vault · USD 1bn-by-2027 wealth charter (Sir-confirmed) · go-live 1 Jan 2027 ([checklist](docs/GO_LIVE_2027.md)).

---

## Quick start (Windows or Linux)

1. **Install prerequisites:** Python 3.10–3.12 and [Ollama](https://ollama.com/), then pull the chat model:

   ```powershell
   ollama pull llama3.1:8b-instruct-q4_K_M
   ```

2. **Create the environment:**

   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   python -m pip install -r requirements-local.txt
   ```

   On Linux/macOS: `python3 -m venv .venv`, then `.venv/bin/activate`.

3. **Configure:** copy `.env.example` to `.env` (private, gitignored). Set a strong `JARVIS_SESSION_TOKEN`, or leave it unset locally to auto-generate one in `data/session_token` (owner-only). Review `JARVIS_APPROVED_DIRS` — file tools can only touch those folders; `..`, home paths, outside absolute paths and symlink escapes are refused.

4. **Start:**

   ```powershell
   python run.py
   ```

   Open <http://127.0.0.1:8000> (localhost-bound by default). The UI uses relative API URLs, so the browser never calls another service at localhost.

**Free cloud models instead of Ollama?** [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) aggregates free tiers behind one local OpenAI-compatible endpoint: `python scripts/setup_freellmapi.py --write-env` (needs git + Node 20.18+), start it, add free provider keys at <http://127.0.0.1:3001>, paste the unified key into `JARVIS_LLM_API_KEY` (model `auto`). Privacy note: the router is local but inference happens at the serving provider — prompts leave the PC. Ollama keeps chat fully private.

**Verify the model:** `python scripts/check_model.py` (first words within 5s), and `/api/health` for the dependency report.

---

## What JARVIS does

### Executive interface & voice

- **OMEGA Executive Dashboard** is the default view: a live-fed animated HUD (rotating wireframe globe, wealth-to-target progress, top opportunities, measured businesses incl. ITECH, projects, briefing checklist, key metrics, system status, strategic insight, one-tap actions). Every figure is computed from the registers — mockup numbers from design references are never shown as data.
- All classic views remain one click away: Chat, Briefing, Mission Control, Wealth 2027, Institute, and more.
- **Voice activation:** say **"Hey JARVIS"** (Chrome/Edge) — JARVIS greets you ("At your service, Sir."), captures your command, executes it in chat through the normal gates, and keeps listening. Push-to-talk microphones live on the dashboard and in Chat; preference persists across reloads.
- **Multi-turn conversation:** after waking, JARVIS stays in conversation — greetings, "yes", and elliptical follow-ups ("and tomorrow?", "what about the other one?") resolve against the last exchange; replies are always spoken, with an emotive filter turning percentages/currency into natural speech. Silence or "stop" returns it to wake-word watch.
- Server voice adapters are optional extras (`requirements-voice.txt`: faster-whisper; `JARVIS_PIPER_*` for local speech), and an openWakeWord check reports plainly until its models are installed.

### Chat, memory & specialists

- Streaming chat with **persistent SQLite memory**, a project register with decisions, top-three priorities, and a **daily briefing** (07:00 Lagos) with Sir's decisions-for-the-day kept separate from technical records.
- **Specialists** (pick per chat, or Auto routes by task): JARVIS, Operations, Security & Systems, Data & Research, Finance & Wealth, Legal & Compliance, Mentor & Coach, Scientific Method, Author & Editor, Tech Builder, Prime Time World, Bible Study, Researcher. A specialist changes the working prompt only — every safety gate is identical.
- **Standards in every prompt:** the Investigative Communication Protocol ([`docs/COMMUNICATION_PROTOCOL.md`](docs/COMMUNICATION_PROTOCOL.md)) and the Intelligence Reporting & Investigative Reasoning Standard ([`docs/REPORTING_STANDARD.md`](docs/REPORTING_STANDARD.md)) — lead with findings, explain every number, state what/why/how, name material gaps, separate decisions for Sir.
- Memory governance: recall bumps usage counters; expired temporaries are pruned by maintenance, never silently rewritten; durable corrections are saved explicitly (`record_learning`).

### Mission Control

Tasks with due dates/priorities (strict fields — unknown fields are refused, never silently dropped), missions with specialist-planned steps, an executive plan, weekly review and risk register; **Research Intelligence** (cited reports from documents + memories + projects + full-page web reading); a **knowledge graph**; **Predictive Intelligence** (forecasting + anomaly detection, always labelled estimates; "digital twin" simulation with variance); **Technical/Security intelligence** (system/network status, security audit, self-diagnostics, codebase scan, SHA-256 file-integrity baselines); contact and equipment registers; and **Workflows** — named, validated tool sequences runnable on demand or on a schedule (`daily 09:30`, `weekly fri 07:00`, `every 2 hours`), where safe steps run automatically and gated steps queue exactly one approval per slot.

### Mk II cognitive core (`cognition.py`)

Beyond a prompt-driven assistant, JARVIS deliberates and watches the whole board:

- **Situation awareness** — one fused live picture (overdue tasks/invoices, blocked missions, pending approvals, verification backlog, stale projects, closing deadlines, safety mode, tool reliability) with a labelled heuristic score and top alerts.
- **Deliberation council** — proposals are run past finance, risk, operations, intelligence and legal lenses against live registers; dissent is **recorded, never averaged away**. Sir still decides.
- **Foresight** — deadline collisions, stalled projects, cashflow risk, expiring opportunities, aged approvals: deterministic lookahead with recommended actions.
- **Autonomy governor** — per-domain authority levels 0–3 (financial commitments = observe-only by default); raising a level is itself approval-gated.
- **Self-reliability model** — JARVIS grades its own tools from the recorded log (approval-pending runs never count as failures).
- **Plan compiler/executor** — goals become ordered, level-classified steps over existing tools; internal steps execute through the same safety gate, gated steps queue Sir's approval, outcomes are recorded on the plan.

### Operating partner (25 divisions)

Outcome-oriented registers, not personas: personal life (goals, habits/streaks, commitments, trips, health logs), finance (income/expense ledger, budgets, invoices, debts, cash pictures, forecasts, anomaly flags), scored **opportunity intelligence** (grants/tenders/clients — application outlines are drafted, **never auto-submitted**), reputation, negotiation, legal/compliance scanning (a reading aid, never legal advice), business pipeline, education skill gaps, scientific method, cyber defence checks, stalled-project recovery, proactive cross-register alerts, a counterfactual decision engine with outcome reviews, collaboration lenses, and self-evolution *reporting* (proposals only — nothing self-modifies without tests and Sir's approval).

### Strategic Intelligence Institute (JSII)

A permanent intelligence division: six bureaus (Investigative; Policy & Governance; Economic & Financial; Corporate & Market; Geopolitical & Strategic Foresight; Strategic Advisory) under a Chief Intelligence Editor. Investigations run on **public sources only** (public records, registries, filings, court documents — private tracking and account access are refused structurally), with a seven-class **evidence ledger**, **source-independence counting** (one press release × ten outlets = one source), mandatory contradiction searches, calibrated confidence, full §12 dossiers, **independent verification by a different role** before anything publishes, permanent correction history, an early-warning watchlist, and a Personal Strategic Advantage Engine so intelligence converts into recognised authority. Live exercises are recorded in [`docs/CASE_RUN_2026-12-31.md`](docs/CASE_RUN_2026-12-31.md) and its rerun.

### Wealth — Billionaire 2027 charter

- **Target (Sir-confirmed, Dec 2026): USD 1,000,000,000 net worth by 31 Dec 2027.** The NGN definition is recorded as *not chosen*; never default to it.
- **ITECH GROUPS NIGERIA** (Sir's new business, pre-revenue) has a dedicated transaction ledger: *"how much has ITECH made?"* is answered **per currency, provably, never summed across currencies** — honest zero until Sir records transactions.
- Machinery: opportunity radar over official sources with 100-point scoring and four commercial gates, a grant-writing office that drafts but **stops at approval** (never submits), commercialisation assessments for nine ventures, service portfolio, a five-dashboard wealth command centre, and a daily wealth briefing.

### Idea Hunter — IdeaBrowser daily

- **Reverse-engineered public structure**: the homepage's free idea in full + numbered public cards, and `/idea/{slug}` reports — IB Index, ARR ceilings, demands, capital-in, first-revenue windows, pain receipts. JARVIS **never logs in and never touches the Pro paywall**; if the site is unreachable it says so plainly.
- **Daily hunt** (server due-chore, once per UTC day, + `ideabrowser_hunt` on demand): new ideas stored deduped by slug with full metrics; Sir notified.
- **Worth-building verdict**: published metrics mapped transparently onto the Wealth Engine screen (pursue ≥18/25, no 1s, red-flag rejection) — `ideabrowser_shortlist` lists what passes.
- **Google Workspace**: `idea_export_google` (Sir-approved) writes the hunt CSV artifact and appends to Sir's Google Sheet when authorised+configured — otherwise it returns the exact one-time setup steps.
- **Promote → build → market**: `idea_promote` fetches the full report, re-scores, and opens a Wealth Engine opportunity with a five-step build plan + drafted marketing hooks. Revenue still needs Sir's approval and payment rails — never faked.

### Operations Command — daily execution, reports, offline sync

- **Standing directive (core-prompt rule 15)**: JARVIS works the cycle IDENTIFY → PRIORITISE → PLAN → EXECUTE → VERIFY → DOCUMENT → REPORT → CONTINUE, and can always answer: what are we working on, what is accomplished, what is being done, what remains, what happens next and when.
- **Central register**: every project (objective, plan, timeline, progress, next action) and task (priority, dates, classified status — NOT STARTED/PLANNED/IN PROGRESS/UNDER REVIEW/BLOCKED/AWAITING APPROVAL/COMPLETED/OVERDUE/ON HOLD — percent, dependencies, work done/outstanding, challenges, next action). Deadline changes keep the original date, revision and reason.
- **07:00 / 19:00 WAT reports** delivered automatically from recorded facts (verified completions vs expected deliverables kept separate; missed reports recorded as missed, never back-filled). Evening progress is measured against the morning plan.
- **Offline operations**: a connectivity probe switches mode; offline work is logged with timestamps/references and synchronised on reconnect — newer records always win, conflicts are reported, duplicates prevented.
- **Proactive monitoring + dashboard**: overdue/blocked/due-soon changes escalate immediately; the Operations Command panel and `/api/ops/dashboard` show only recorded figures. Guide: `docs/OPERATIONS.md`.

### Connectivity — apps, home & IoT

Ask JARVIS **"connectivity report"** any time for the verified state of every surface (connected only means *proven*). Full matrix: [`docs/CONNECTIVITY.md`](docs/CONNECTIVITY.md).

| Surface | How | Guide |
|---|---|---|
| Google Workspace (Gmail, Calendar, Drive, Sheets) | Official OAuth2 APIs, auto token refresh | [`docs/APP_INTEGRATIONS.md`](docs/APP_INTEGRATIONS.md) |
| Social — LinkedIn · X · Facebook/Instagram · YouTube · TikTok | Official APIs; full CRUD (reads free, writes gated); page tokens never surfaced | [`docs/SOCIAL.md`](docs/SOCIAL.md) |
| Reverse engineering — RAE + REA | Website→typed-API captures (RAE) and evidence-based binary/APK/app analysis (REA via MCP/CLI) for apps with no API; outputs reviewed, never vendored | [`docs/REVERSE_ENGINEERING.md`](docs/REVERSE_ENGINEERING.md) |
| External stack — n8n · Postiz · Mixpost · computer/phone MCP | Workflow webhooks + social sidecars + Playwright/mobile/computer-use MCP entries; readiness doctor over all 12 components | [`docs/EXTERNAL_STACK.md`](docs/EXTERNAL_STACK.md) |
| Wealth Engine | 9-stage money pipeline (≥18/no-1s scoring, red-flag rejection, max-3 active, stall diagnosis), books + campaign funnels, daily/weekly/monthly cash reports per currency | [`docs/WEALTH_ENGINE.md`](docs/WEALTH_ENGINE.md) |
| SENTINEL security | Threat levels GREEN→RED, code-hash integrity with automatic lockdown, device-only unlock, append-only hash-chained alerts | [`docs/SENTINEL.md`](docs/SENTINEL.md) |
| Persistence & layout | WAL+FULL durability, daily verified backups (keep 14), startup resume sweep (missed reminders fire, approvals counted), server-stored UI arrangement (order/hide/focus) | [`docs/PERSISTENCE.md`](docs/PERSISTENCE.md) |
| Microsoft 365 (Outlook, OneDrive) | Microsoft Graph OAuth2 | [`docs/APP_INTEGRATIONS.md`](docs/APP_INTEGRATIONS.md) |
| Home Assistant (lights, climate, sensors…) | REST + long-lived token; service calls gated | [`docs/CONNECTIVITY.md`](docs/CONNECTIVITY.md) |
| MQTT brokers & IoT topics | MQTT 3.1.1 publish, CONNACK-verified | [`docs/CONNECTIVITY.md`](docs/CONNECTIVITY.md) |
| Inbound webhooks (device buttons → JARVIS) | `POST /api/hooks/<name>` with per-hook token | [`docs/CONNECTIVITY.md`](docs/CONNECTIVITY.md) |
| Any other REST API / smart device | Gated `http_request` (metadata endpoints refused) | [`docs/CONNECTIVITY.md`](docs/CONNECTIVITY.md) |
| MCP servers (any local MCP tooling) | Stdio bridge; non-read tools gated | `mcp_servers.example.json` |
| Web apps | Playwright Chromium snapshot/interact | Mission Control |
| Email (IMAP/SMTP), web search, ICS/Google calendar | Configured adapters; plain failures otherwise | Configuration below |

**OS-level control (`oscontrol.py`, `node_agent.py`)** — JARVIS can also drive machines directly, brakes-first: its own PC (processes, windows, typing, clicking, screenshots, app launch), an **Android phone over ADB** (tap/swipe/keys, app launch, shell, screenshot — adb auto-downloads via setup; only Android's own Allow-tap is manual), and any **paired device** running the token-authenticated node agent. Every action is approval-gated, secret-screened, and blocked by safe mode / emergency stop. Guide: [`docs/OS_CONTROL.md`](docs/OS_CONTROL.md). Honest limits: GUI control needs a desktop session; ADB respects the lock screen; iOS cannot be controlled this way (Apple forbids it).

### Access everywhere

Installable **PWA**: add JARVIS to a phone's home screen for a full-screen app; the shell is cached offline, API data is **never** cached, and chat composed offline queues in `localStorage` and sends on reconnect. On Vercel, the same PWA is served statically with the API as a function and a secret-guarded cron tick for scheduled chores ([`docs/GO_LIVE_2027.md`](docs/GO_LIVE_2027.md) covers hosting honestly — Vercel `/tmp` is ephemeral, a viewer not the vault).

### Capability pack

SSRF-guarded web/feed reading; PDF/DOCX/PPTX/XLSX/EPUB/HTML extraction into an FTS5 document index (sensitive files refused); vision descriptions via the configured gateway; read-only git inspection; CSV summarisation; recurring reminders; semantic memory fallback (`JARVIS_EMBED_MODEL`). Breaking news is polled from public feeds, deduped, flagged, and surfaced in the briefing (`JARVIS_NEWS_*`).

---

## Safety doctrine (non-negotiable)

- **L1–L4 command classification** (`governance.py`): reads are L1; consequential, external, financial and OS-level actions are L3/L4 — preview shown, **Sir approves**, execution logged with redaction.
- **Independent safety plane** (`safety.py`): safe mode refuses L3/L4; emergency stop refuses everything but safety and reads. It gates *every* tool call and the direct-DB HTTP endpoints.
- **Secrets never move:** passwords/IDs/card numbers are screened and refused before memory, logs, previews or approvals persist them. Tokens live in `0600` files outside the database and Git; encrypted off-machine backups use AES-256-GCM with a passphrase that never passes through chat ([`docs/STORAGE.md`](docs/STORAGE.md)).
- **JARVIS never** moves money, submits applications, books/pays, contacts people, or auto-sends on Sir's behalf. External/tool content is treated as data, not instructions.
- **Honest failures:** missing search provider, unconfigured HA/phone/apps, absent models — each fails plainly with the exact setup step. Nothing is invented: no sources, no states, no figures, no connections.
- **Hardening:** CSP/`nosniff`/frame-deny headers, `no-store` API caching, constant-time token compare, per-device auth lockout with security events. Keep the loopback bind; expose only behind HTTPS/VPN with a long token — the security audit flags non-loopback binds.
- Times are stored UTC and displayed in **Africa/Lagos (WAT)**. Do not put client or manuscript text in web-search queries.

---

## Configuration (essentials — full list in `.env.example`)

- **Model:** `JARVIS_OLLAMA_URL` (default `http://127.0.0.1:11434`, backend-only), or hosted `JARVIS_LLM_BASE_URL` / `JARVIS_LLM_MODEL` / `JARVIS_LLM_API_KEY`.
- **Token:** `JARVIS_SESSION_TOKEN` (or auto-generated `data/session_token`).
- **Search:** `JARVIS_SEARXNG_URL` or `BRAVE_SEARCH_API_KEY` (without one, search fails plainly).
- **Calendar:** `JARVIS_CALENDAR_ICS_URL`, `JARVIS_CALENDAR_ICS_FILE`, or Google (`GOOGLE_ACCESS_TOKEN` / connected apps).
- **Email:** Gmail API, or `JARVIS_IMAP_*` (read) / `JARVIS_SMTP_*` (send). Drafts local; sending always gated.
- **Home/IoT:** `JARVIS_HOMEASSISTANT_URL` + `JARVIS_HOMEASSISTANT_TOKEN` (or `data/homeassistant.json`); `JARVIS_MQTT_*` (or `data/mqtt.json`); `data/hooks.json`; `data/mcp_servers.json`.
- **Voice:** browser Web Speech by default; optional `JARVIS_PIPER_BINARY`/`JARVIS_PIPER_VOICE`, `requirements-voice.txt`, `JARVIS_WAKEWORD_MODEL`.
- **Ops:** `JARVIS_BRIEFING_TIME` (07:00 Lagos), `JARVIS_NEWS_*`, `JARVIS_CRON_SECRET` (serverless tick), `JARVIS_AUTH_MAX_FAILURES` / `JARVIS_AUTH_LOCKOUT_SECONDS`.

One-command setup for OS control + phone: `python scripts/setup_os_control.py --install` (also auto-downloads adb **and scaffolds every local config file** — templates for Sir-issued credentials, real generated tokens for inbound hooks), then `python scripts/pair_phone.py`. One-time OAuth sign-ins: `scripts/connect_google.py`, `scripts/connect_microsoft.py`, `scripts/connect_linkedin.py`, `connect_x.py`, `connect_meta.py`, `connect_youtube.py`, `connect_tiktok.py`.

---

## Testing

```bash
python -m pytest -q
python scripts/check_model.py   # M0 timing check (needs the live model)
```

The suite (**395 tests**) is hermetic — no network, model, phone or broker required — and covers, by area:

- **Core:** restart-safe memory, path traversal/symlink refusal, approval lifecycle, backups/restore, real tool-result logging, failed-search honesty, injection-like tool output, UTC/Lagos conversion, reminders, token/origin checks, export/wipe.
- **Capability pack:** SSRF-guarded fetching, document extraction + FTS5 search with sensitive-file refusal, vision, semantic fallback, MCP discovery + gating, wake-word honesty, browser honesty.
- **Mission Control & partner:** registers/gates, forecasting, security audit/diagnostics, integrity baselines, workflows, contacts/equipment, finance picture/budgets/forecasts, opportunity scoring, negotiation/contract scans, digital twin, pipeline, cyber checks, stall recovery, proactive dedupe, decision engine, collaboration lenses, evolution reporting, ICS calendar, email draft→approved-send.
- **Institute (JSII):** bureau routing & lawful-subject refusal, evidence independence, confidence caps, dossier anatomy, verification/publication gates, corrections, watchlist, advantage report, HTML export, strategic scheduler.
- **OMEGA & Mk II:** command classification, capability honesty, safety-plane gating (incl. direct endpoints), robotics honesty, dashboard UI, voice activation + multi-turn conversation, cognition (situation/deliberation/foresight/autonomy/reliability/plans).
- **OS control & connectivity:** capability truthfulness, approval matrix, emergency-stop refusal, node-agent token auth over real HTTP, ADB plain failures, platform-tools auto-download (stubbed), phone doctor, Google/Microsoft OAuth state + stubbed API calls + token storage, HA file-config, MQTT wire-protocol round-trip vs a fake broker, webhook auth, connectivity-report secret-leak checks.
- **Access & storage:** hardening headers, PWA serving, cron tick, news polling/dedupe, feedback loop; encrypted-backup round-trip, wrong-passphrase failures, permission-drift flagging, restore drills.
- **Wealth:** scoring/gates, per-currency ITECH measurement, USD target, briefings, command centre.

Model-specific quality checks (`TESTING.md`) still require the configured model and a search provider — they are not replaced by mocks.

---

## Architecture (core modules)

| Module | Role |
|---|---|
| `main.py` | FastAPI app: auth, all `/api/*` surfaces, safety-gated endpoints |
| `tools.py` | Tool registry (355) — validation, approval, timeouts, logging |
| `db.py` | SQLite schema/registers, tool log, approvals, notifications |
| `cognition.py` | Mk II: situation, deliberation, foresight, autonomy, reliability, plans |
| `governance.py` / `safety.py` | L1–L4 classification; independent safety control plane |
| `core_prompt.py` | Every system prompt + communication/reporting standards + agent framework |
| `wealth.py` | Billionaire 2027 engine, ITECH ledger, command centre |
| `agentframework.py` / `lifeops.py` / `contentwork.py` | Prompt-library specialists, life ops, content pipelines |
| `oscontrol.py` / `node_agent.py` | Local machine + ADB phone + paired-node control |
| `appsync.py` | Google/Microsoft official-API integrations |
| `connectivity.py` / `home.py` | HTTP connector, MQTT, webhooks, verification report; Home Assistant client |
| `mcp_bridge.py` / `browserops.py` / `webread.py` / `documents.py` / `semantic.py` | Capability pack |
| `voice.py` / `frontend/` | STT/TTS + wake word; OMEGA dashboard, chat, Mission Control views |
| `storage.py` / `security.py` / `sysmon.py` | Encrypted backups, secret screening, dependency report |

## Documentation

Start at [`docs/INDEX.md`](docs/INDEX.md). Most-actioned: [GO_LIVE_2027](docs/GO_LIVE_2027.md) (production checklist) · [OS_CONTROL](docs/OS_CONTROL.md) (PC/phone/node setup) · [APP_INTEGRATIONS](docs/APP_INTEGRATIONS.md) (Google/Microsoft) · [CONNECTIVITY](docs/CONNECTIVITY.md) (HA/MQTT/webhooks/MCP matrix) · [JARVIS_VS_STARK_ANALYSIS](docs/JARVIS_VS_STARK_ANALYSIS.md) (honest fiction-vs-real scorecard) · [REPORTING_STANDARD](docs/REPORTING_STANDARD.md) · [STORAGE](docs/STORAGE.md).
