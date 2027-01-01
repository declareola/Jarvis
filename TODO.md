# JARVIS To-Do List

Everything below is built in code. The only items left for Sir are the
physical/human steps: run `scripts/check_model.py` on the target PC (M0
timing), set the top three priorities in the Briefing view, optionally
configure calendar/email credentials, and the one-week daily-use trial (M3).

## Before starting
- [x] Create a private Git repository with a `.gitignore` for secrets and data
- [ ] Note PC RAM, GPU and free disk space *(Sir's machine)*
- [ ] Set the top three priorities in the Briefing view; JARVIS is the PAIOS front end

## M0: Model check
- [x] `scripts/check_model.py` times the first word and a full reply
- [x] `/api/health` reports provider, model endpoint reachability and every integration
- [ ] Install Python 3.10 to 3.12 and Ollama; pull `llama3.1:8b-instruct-q4_K_M` *(Sir's PC)*
- [ ] Run the timing check and the 20-try tool-calling test on the target PC *(Sir's PC)*

## M1: Core
- [x] Project skeleton and config file
- [x] Chat page served on localhost only (cloud mode needs a set session token)
- [x] SQLite database (see ARCHITECTURE.md), FTS5 search
- [x] Save and search memory; view, edit and delete memories
- [x] Project register with decisions and staleness flags
- [x] Short core prompt per request, optional full charter toggle
- [x] Top-three priority register (Briefing view)

## M2: Tools and safety
- [x] Tool router with input validation, timeouts and real-result logging
- [x] `search_web` (SearXNG or Brave), `read_file`/`write_file`/`list_files`/`delete_file` in approved folders
- [x] `set_reminder` with Lagos confirmation preview
- [x] Approval screen for risky actions (full content, Cancel default)
- [x] Action log view

## M3: Prove it
- [x] Automated suite: 395 tests (`python -m pytest -q`), incl. restore round-trip, the capability pack, Mission Control, Access/Security/News/Learning, the operating-partner divisions, the Strategic Intelligence Institute, secure storage, the OMEGA core, the Prompt Library/Billionaire 2027 build, the OMEGA Executive Dashboard UI, voice activation, multi-turn voice conversation, and the Mk II cognition core (situation awareness, deliberation council, foresight, autonomy governor, self-reliability, plan compiler/executor, OS-level control)
- [x] OS-level control layer: local machine automation, Android phone via ADB, token-authenticated node agent for paired devices — capability-detected, approval-gated L3, emergency-stop covered; installer `scripts/setup_os_control.py`, guide `docs/OS_CONTROL.md`
- [ ] Sir, on the JARVIS PC: run `python scripts/setup_os_control.py --install` (auto-downloads adb/platform-tools too), pair the phone with `scripts/pair_phone.py` (USB or Wireless debugging; only the phone-side Allow tap is Sir's), optionally start `node_agent.py` on other devices — step-by-step in `docs/OS_CONTROL.md`
- [x] Automatic setup: platform-tools auto-download (verified zip, traversal-safe), `phone_doctor` diagnosis + safe auto-repairs, approval-gated in-chat `os_setup_run` ("set yourself up, JARVIS")
- [ ] Sir, one-time (~5 min each): Google OAuth client (Desktop app) → `data/google_client.json` → `scripts/connect_google.py`; Azure app registration → `data/microsoft_client.json` → `scripts/connect_microsoft.py` — click-by-click in `docs/APP_INTEGRATIONS.md`; afterwards JARVIS refreshes tokens automatically
- [x] Connectivity verification: `connectivity_report` across 12 surfaces (HA, Google/Microsoft, phone, node, MQTT, MCP, browser, email, webhooks, wake word, search); gated `http_request` universal connector + MQTT publish; inbound `/api/hooks/{name}` for IoT triggers; HA `data/homeassistant.json` fallback — `docs/CONNECTIVITY.md`
- [ ] Sir, as wanted: configure Home Assistant token (`data/homeassistant.json`), MQTT broker (env or `data/mqtt.json`), webhook hooks (`data/hooks.json`), MCP servers (`data/mcp_servers.json`) — verify any time with "connectivity report"
- [x] Auto-configuration scaffolding in `setup_os_control.py --install`: all local config templates (HA/MQTT/Google/Microsoft/LinkedIn/X/Meta/TikTok) create-if-absent with PASTE_ placeholders every loader treats as unconfigured; real generated hook tokens; MCP example copied
- [x] Social CRUD connectors (`social.py`): LinkedIn, X, Facebook Page + Instagram, YouTube (incl. resumable upload), TikTok — reads L1, writes approval-gated + secret-screened, page tokens never surfaced; connect scripts per platform (loopback+PKCE)
- [ ] Sir, one-time per platform: developer app + credentials into the scaffolded `data/*_client.json`, then its `scripts/connect_<platform>.py` sign-in — steps in `docs/SOCIAL.md` (platform approvals/audits noted honestly per platform)
- [x] Reverse-engineering integrations wired (`reverseeng.py` + `docs/REVERSE_ENGINEERING.md`): RAE (website→typed-API capture) installed by `setup_os_control.py --install` (uv/pip, advisory, `--no-reverse-eng` skips) with HAR secret-handling rules; REA (rea-agents MCP/CLI evidence analysis) registered in the MCP example (Node series checked honestly — this sandbox's Node 22.22.3 correctly reads unsupported), `reverse_engineering_status` L1 doctor + connectivity surface (18th)
- [ ] Sir, as wanted: upgrade Node.js to a REA-supported series (22.23.4+/24.22.1+/26.12.1+) on his PC, then use RAE captures / REA analyses for apps with no official API — outputs reviewed + secret-scrubbed before becoming connectors
- [x] External open-source stack wired (`extstack.py` + `docs/EXTERNAL_STACK.md`): 12-component doctor (`external_stack_status` L1 + connectivity surface 19), scaffolded `data/n8n.json`/`postiz.json`/`mixpost.json`, gated `n8n_trigger` + `postiz_publish` (Postiz public API v1, keys header-only) + `postiz_integrations`; MCP example gains mobile-mcp/computer-use/ha-mcp; `setup --install` warms npx/uvx caches, pulls n8n image (Docker), builds open-computer-use when git+Node+pnpm+Rust present (advisory, `--no-external-stack` skips)
- [ ] Sir, on his PC: start n8n (Docker/npm) + paste `base_url` into `data/n8n.json`; Postiz self-host/cloud + API key into `data/postiz.json` (AGPL sidecar); Mixpost only if he wants the PHP alternative (Lite limits/Pro noted); Ari VoiceCommand Windows release if wanted; pip voice libs (`openwakeword`, `faster-whisper`) into JARVIS venv; Xiaozhi only with physical ESP32 hardware
- [x] Wealth Engine built (`wealthengine.py` + `docs/WEALTH_ENGINE.md`): hunter profile, 9-stage pipeline (≥18/no-1s scoring, red-flag rejection, max-3 active), attempts + stall diagnosis, fastest-cash-30, books + campaign funnels, daily/weekly/monthly recorded-cash reports — 12 tools
- [ ] Sir: answer the profile questions once (weekly hours, starting budget, income target + date, risk limit, assets/contacts, won't-do lines) via "wealth profile" — then hunt across all sectors for real
- [x] SENTINEL built (`sentinel.py` + `docs/SENTINEL.md` + core-prompt rule 14): threat assessment incl. fake-security-channel spoofing, append-only hash-chained events, code-hash baseline (scheduled checks in due chores), code-enforced lockdown with device-endpoint-only unlock (no unlock tool by design), auth-lockout surfacing — 4 tools + `/api/sentinel/*`
- [ ] Sir, one-time: run `sentinel_integrity_check` (or wait for the first scheduled chore) to create the integrity baseline and confirm the watched files; keep AV/firewall/disk encryption on and an offline backup tested
- [x] Persistence guaranteed (`persistence.py` + `docs/PERSISTENCE.md`): WAL + synchronous=FULL, daily verified backups (keep 14, in due chores), startup resume sweep (integrity + missed reminders fired + pending approvals counted + resume notification), `persistence_status`/`backup_now`/`work_resume_sweep` tools + connectivity surface (20th)
- [x] Sir-arranged UI (`uilayout.py`): server-stored tab order/hidden tabs/focus mode applied on load + live ~30s, chat-driven rearrangement (`ui_layout_set` incl. presets), Settings preset buttons, rails (chat+settings unhideable, ≥2 visible, unknown rejected), factory reset
- [ ] Sir, as wanted: copy `data/backups/` off his PC occasionally (local backups can't survive a dead disk — guide says so plainly); ask JARVIS "minimal tabs" / "focus mode" anytime the interface feels crowded
- [x] Voice activation built: "Hey JARVIS" wake word (browser, Chrome/Edge) with spoken greeting, command capture, auto-resume listening, dashboard mic/wake controls, globe activation states, persisted preference; server openWakeWord via approval-gated `download_wake_models` tool (Sir runs once on his PC). Honest Stark comparison: `docs/JARVIS_VS_STARK_ANALYSIS.md`
- [x] Animated OMEGA Executive Dashboard built to Sir's reference image (`docs/OMEGA_UI_REFERENCE.png`): default landing view, rotating wireframe globe + orbit rings + pedestal pulses, live wealth/opportunities/ITECH/projects/briefing/metrics/system panels, command tiles, strategic insight, quick actions and Execute Plan — fully animated CSS/SVG (18 keyframe sets, reduced-motion respected), figures live-only

## Communication protocol — all divisions (built)
Sir's Investigative Communication and Findings Protocol filed at `docs/COMMUNICATION_PROTOCOL.md`.
- [x] Core prompt: `COMMUNICATION_PROTOCOL` block appended to every system prompt (general + specialists, full-charter included) — WHAT/WHY/HOW framework, explained findings, evidence-class discipline, confidence reasons, material-gap follow-up questions, structured recommendations, plain language, error honesty
- [x] Specialist addenda: short protocol reminder tail on every non-general specialist
- [x] Dossiers/exports: `what_why_how` section, per-finding explained (establishes/matters/limitations/action), `follow_up_questions` derived only from genuine gaps (capped at 5), structured `recommendations` (immediate/medium/long-term with owner + information required) rendered in HTML exports
- [x] Weekly digest + briefing carry the same fields: weekly `follow_up_questions`/`recommendations`; briefing `recommended_actions` from live alerts rendered in the partner card
- [x] Live five-case exercise run through JARVIS's own API (interlocking Institute/finance/decision/life cases; results in `docs/CASE_RUN_2026-12-31.md`) — exposed and fixed a forward-stepping forecast-window bug in `finance.cashflow_forecast` (now trailing 6 months, regression-tested)
- [x] Five-case rerun same day (`docs/CASE_RERUN_2026-12-31.md`): all outcomes reproduced; forecast fix and communication protocol verified live; exposed and fixed HTTP `/api/tasks` silently dropping the `due` field (now parsed like the tool layer, unknown fields 422, regression-tested)
- [ ] Audit remaining `*In` request models for the same silent unknown-field drop fixed on `TaskIn`; apply `extra="forbid"` (or explicit handlers) where a dropped field could lose data
- [x] Sir's Intelligence Reporting and Investigative Reasoning Standard (`docs/REPORTING_STANDARD.md`) applied across all divisions: `REPORTING_STANDARD` appended to every prompt after the communication protocol (+ specialist reminder tail); dossiers carry `judgement`/`risk_assessment` rendered in exports; weekly digest returns `judgement`; briefing `decisions_for_sir` separates Sir's decisions from register-evidence actions. Findings before technical records; passing tests never presented as analytical proof
- [x] JARVIS OMEGA core built from `docs/JARVIS_OMEGA_Master_Architecture.pdf` (roadmap/states in `docs/OMEGA_ROADMAP.md`): governance (L1–L4 command classification, §40 capability register, §37 transparency, §38 conflict register, §§21–22 controlled improvements), safety control plane (§27 — modes gate all tool execution incl. direct HTTP endpoints; emergency stop halts robot missions; interlocks register), autonomous-systems core (§16 — robot/telemetry/mission registers with honest connection states). PDF filed under `docs/`
- [x] Prompt Library v2 + Billionaire 2027 built from both supplied PDFs (`docs/PROMPT_LIBRARY_WEALTH_ROADMAP.md`): agent framework/scorecard/delegation/tech register, 18 mega-prompts mapped to divisions, wealth radar/scoring/gates/grant office/command centre, life & content workbench; PDFs filed under `docs/`
- [x] Go-live production checklist written: `docs/GO_LIVE_2027.md` (setup steps, `.env` table with how to obtain each value, first-day seeding, backup/restore drill, rollback, optional-capability instructions)
- [x] Sir decisions taken (Dec 2026): billionaire definition = **USD 1 billion** (set confirmed in the target register via the approval flow); ITECH GROUPS NIGERIA = Sir's new pre-revenue business with a dedicated per-currency measurement ledger (`business_transactions` + `business_performance`, honest zero baseline)
- [ ] Sir: seed verified starting net worth per currency (wealth positions with sources), choose first productised services with pricing, record ITECH transactions as they happen
- [ ] Sir-side OMEGA provisioning: robot/drone hardware + SDK (ROS 2 or vendor), Home Assistant token, search provider, model keys — each flips its capability-register state only when verified end-to-end
- [ ] Physical interlock tests on real devices (recorded via `test_interlock`), safe-shutdown drill, backup-restore drill on Sir's PC
- [x] Back up the database and restore it (Settings → Backup & restore)
- [ ] Use daily for one week and log failures *(Sir)*
- [ ] Fix the top five failures from that week *(after the trial)*

## M4: Voice
- [x] Push-to-talk recording (browser Speech API; server faster-whisper fallback)
- [x] Transcription: browser by default, optional faster-whisper (`requirements-voice.txt`)
- [x] Speech output: browser read-aloud, optional local Piper (`JARVIS_PIPER_*`)
- [x] Spoken actions still need on-screen approval

## V2/V3 built alongside
- [x] Calendar read (ICS file/feed or Google Calendar API)
- [x] Email read and draft (Gmail API or IMAP); email sending behind approval (V3)
- [x] Wake word ("Hey JARVIS") in Chromium browsers; server openWakeWord remains an optional future adapter
- [x] Daily briefing (view, `daily_briefing` tool, 07:00 Lagos notification)
- [x] Specialist agents as prompt profiles under the one orchestrator
- [ ] Phone access / PWA install *(future; the UI is responsive today)*

## Capability pack (built)
- [x] Web reading (`fetch_webpage`, trafilatura + stdlib fallback, SSRF guard) and feeds (`read_feed`, feedparser)
- [x] Documents: PDF/OOXML/EPUB/HTML extraction (pypdf + stdlib), FTS5 chunk index, sensitive-file refusal; `read_document`, `index_documents`, `search_documents`
- [x] Vision descriptions (`describe_image`), read-only git status/log, CSV summaries with group-by means
- [x] Semantic memory recall via embeddings with FTS5 fallback (`JARVIS_EMBED_MODEL`)
- [x] Recurring reminders (daily/weekly, self-rescheduling) and memory maintenance (`consolidate_memories`, daily prune)
- [x] MCP bridge: stdio servers from `JARVIS_MCP_SERVERS`/`data/mcp_servers.json`, on-demand discovery, approval for non-read-only tools
- [x] Server-side openWakeWord check that fails plainly until its ONNX model files are installed
- [ ] Install openWakeWord ONNX models on the target PC *(Sir's machine; endpoint reports status honestly until then)*
- [ ] Deferred heavyweight options, only if needed: Docling, Crawl4AI, mem0, sqlite-vec

## Mission Control departments (built)
- [x] Tasks, missions with auto-planned steps, executive plan, weekly review, risk register (Mission Control view)
- [x] Research reports combining local index/memories/projects with web search + page reads, saved with citations
- [x] Knowledge graph: explicit links plus derived relations (project/tasks/missions/equipment/research)
- [x] Predictive analytics: CSV forecasts (linear/seasonal/SES), anomalies, correlations, growth scenarios
- [x] Technical + security intelligence: system/network status, security audit, self-diagnostics, improvement backlog, codebase scan, SHA-256 file-integrity baselines
- [x] Creative intelligence: meeting briefs, action items, text repurposing/outlines, engineering calculators, OpenSCAD generation
- [x] Contacts and equipment registers (telemetry + maintenance due dates), briefing integration
- [x] Workflows: validated tool sequences, on-demand runs, schedules; safe ones auto-run, gated ones queue one approval per slot
- [x] Home Assistant integration (`JARVIS_HOMEASSISTANT_URL`/`JARVIS_HOMEASSISTANT_TOKEN`); service calls approval-gated
- [x] Browser automation via Playwright (`browserops.py`), SSRF-guarded, plain failure until Chromium is installed
- [ ] Install Playwright Chromium on the target PC: `python -m playwright install chromium` *(Sir's machine)*
- [ ] Optionally configure Home Assistant token and register real equipment/contacts *(Sir's machine)*

## Access everywhere, news & learning (built)
- [x] PWA: installable on phones, offline app shell, offline chat queue with auto-send on reconnect, connection pill
- [x] Web deploy: Vercel static PWA routes + secret-guarded cron tick for scheduled chores
- [x] Hardening: CSP/nosniff/no-frame/HSTS headers, API no-store, per-device token lockout, security-event log, exposure checks in the audit
- [x] Breaking-news monitor: scheduled feed polling, dedupe, breaking flags, notifications, briefing + Mission Control cards
- [x] Learning loop: reply feedback buttons, memory-use tracking on recall, weekly/on-demand learning reviews, `record_learning` lessons
- [ ] Install JARVIS on Sir's phone from the browser (Add to Home Screen) and test offline there *(Sir's machine)*
- [ ] On Vercel, set `JARVIS_SESSION_TOKEN` + `JARVIS_CRON_SECRET` (and model/search keys) *(Sir's hosting account)*
- [ ] Tune `JARVIS_NEWS_FEEDS` to Sir's preferred sources *(Sir's machine; defaults work out of the box)*

## Operating-partner divisions — 25-division build (built)
- [x] Personal life registers: goals, habits with streaks/weekly adherence, commitments, important dates with next-occurrence logic, trips, life dashboard, personal-vs-professional conflict detection, performance assessment
- [x] Finance intelligence: income/expense ledger, budgets with overrun flags, invoices with overdue follow-up, debts, available-vs-committed-vs-projected cash picture, subscription renewals, anomaly detection, cash-flow forecasts, profitability by category — records only, never moves money
- [x] Opportunity intelligence: scoring vs Sir's profile, web scan behind the configured search provider (plain failure otherwise), deadline alerts, organisation-profile briefs with draft-only application outlines
- [x] Reputation: per-venture brands, mention register with sentiment and impersonation flags, reputation report
- [x] Negotiation & legal: positions/leverage/thresholds, offer comparison, counterparty simulation; contract clause scanning, legal matters register, compliance deadlines, audit prep (law vs interpretation vs open questions kept apart)
- [x] Digital twin: process simulation with bottleneck/cost analysis, alternatives comparison, simulated-vs-actual variance
- [x] Business operations: lead pipeline (follow-ups due, stale leads, close rate), suppliers, operations report, automation recommendations
- [x] Education: skill-gap analysis, weekly learning paths, study log/report, reading list
- [x] Scientific method: hypothesis/experiment templates, feasibility checks, reproducibility reviews, evidence maps
- [x] Health & wellbeing: validated activity/sleep/fitness/nutrition logs with trends — organisational only, never diagnoses or advises treatment
- [x] Cyber defence: phishing scoring, strength-only password checks (endpoint-only, never logged), connected-systems inventory with review dates, backup verification against the SQLite integrity check, security-event correlation
- [x] Project ownership: stalled-project detection (14d), recovery plans, lifecycle report, closure checklists — projects stay managed until Sir closes/suspends them
- [x] Proactive monitoring: hourly cross-register situational alerts (funding deadlines, overdue commitments/invoices, budget overruns, stalled projects, offline equipment, failed workflows…) prioritised by urgency/impact, notified with 20h dedupe; wired into briefing, scheduler chores and the cron tick
- [x] Decision engine: expected value with best/expected/worst cases, ranked recommendation, saved records with outcome reviews
- [x] Agent collaboration: multi-lens review panels (finance/research/risk/operations/…) surfacing disagreements for Sir to adjudicate, plus register evidence packs
- [x] Self-evolution: tool reliability from the action log, completion rates, dependency pin/drift checks, 25-division capability map, approval-gated system-test runs — proposals only, never silent self-modification
- [x] Surface: ~108 new tools (199 total), REST endpoints under `/api/life/*` …, Mission Control cards (life, money, pipeline, legal/reputation/cyber, proactive/evolution), briefing partner section, four new specialist profiles, live partner context in chat
- [ ] Sir-side: configure a web search provider (SearXNG/Brave) so opportunity/mention scans return real results; optionally connect Home Assistant for the physical-world register *(Sir's machine)*

## Strategic Intelligence Institute — JSII (built)
Blueprint filed at `docs/JARVIS_Strategic_Investigative_Intelligence.pdf` (index: `docs/INDEX.md`). Division 26, permanent and first-class.
- [x] Six bureaus with remits/desks: Investigative; Policy & Governance; Economic & Financial; Corporate & Market; Geopolitical & Strategic Foresight; Strategic Advisory & Decision Science — subjects auto-route by type
- [x] Investigation assignments: lawful source plan per subject type, evidence requirements, deliverables by depth (rapid/full/forensic), the five strategic questions; private-target subject types refused structurally (OSINT boundaries, §9)
- [x] Evidence ledger: seven-class protocol (§12), stance tracking (supports/challenges), source register with independence groups and confidential-source handling (codename only), primary-source share
- [x] Source-independence counting: corroboration requires ≥2 distinct source families per claim — press-release repetition counts once (§17.1)
- [x] Calibrated confidence: deterministic from corroboration/primary share/contradictions/unverified share; single-family ledgers capped at medium; empty is unknown (§17.12)
- [x] Dossiers: full §12 anatomy (objective, methodology, source register, evidence, chronology, findings, contradictions, financial/legal/stakeholder implications, alternatives, confidence, unresolved questions, recommendations, further-investigation gaps) saved as draft products; 15 product types
- [x] Independent verification (§11): verifier role must differ from investigator; checks traceable sources, corroboration, contradictions, high-impact COI disclosure → pass/conditional/fail; publication approval-gated and refused unless verified; append-only correction history (§17.10)
- [x] Foresight watchlist with review dates (overdue/due-soon), wired into proactive alerts and the briefing
- [x] Personal Strategic Advantage Engine (§13): professional/intellectual/commercial positions with evidence refs, coverage gaps, open-opportunity pipeline context
- [x] Command centre: Mission Control Institute card + quick-open investigation form; dashboard figures counted live from registers only (§15); Chief Intelligence Editor specialist with auto-hints
- [x] Product export: printable HTML rendering of any product with its live ledger (findings/independence, contradictions, chronology, confidence reasons, correction history) into the approved `intel-exports/` folder, `body_path` recorded — approval-gated write
- [x] Evidence collection: web-search hits staged into the ledger as unverified/contextual with URL dedupe for human classification (never auto-trusted); plain failure without a search provider
- [x] Weekly strategic report: scheduler hook in `_run_due_chores` generates the digest draft at most once per 6 days from live register figures; manual trigger via tool/API
- [ ] Sir-side: pick the first subjects (a bank, a bill, a proposal) and open real investigations; configure web search so source collection can be populated from live public records *(Sir's machine)*

## Secure storage — the vault architecture (built)
Full design and operating procedure: `docs/STORAGE.md`.
- [x] Local-first vault: live SQLite (WAL) + all registers in the `0700` data dir on Sir's machine; secrets (`.env`, `session_token`, backup passphrase) in `0600` files outside the database, all Git-ignored
- [x] Plain local backups with consistent online snapshots + integrity-checked restore (existing, now inventoried)
- [x] Encrypted backups (`.db.enc`): AES-256-GCM + PBKDF2-HMAC-SHA256 (600k), per-file salt/nonce, plaintext snapshot deleted after encryption; passphrase from `JARVIS_BACKUP_PASSPHRASE` env or `data/backup_passphrase` only — never tool arguments/logs; wrong/missing passphrase fails plainly
- [x] Encrypted restore: decrypt → integrity check → swap, approval-gated; `storage_report` flags permission drift, missing passphrase, stale backups; Mission Control storage card; `/api/storage/*` endpoints
- [x] Cloud honesty documented: Vercel `/tmp` is ephemeral — viewer surface, not the vault; PostgreSQL (Supabase) migration path specified through `db.py` for when concurrency requires it
- [ ] Sir-side one-time setup *(Sir's machine)*: full-disk encryption on; set the backup passphrase (env or 0600 file) and store a separate copy; tighten `.env` to 0600; run "storage report", create the first encrypted backup, copy it off-machine (3-2-1), and run one decrypt-only drill
