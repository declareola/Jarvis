# Architecture

## Flow

```
Browser chat (localhost)
        |
   FastAPI backend  --->  Ollama (Llama 3.1 8B)
        |
  Orchestrator: prompt + memory + tool calls
        |
  Permission check --> Approval (if risky) --> Tool --> Log
        |
     SQLite
```

One orchestrator and no sub-agents in version 1.

## Stack

| Part | Choice |
|---|---|
| Language | Python |
| Backend | FastAPI |
| Frontend | Plain HTML, CSS, JavaScript, kept separate from backend |
| Model server | Ollama, native tool calling |
| Storage | SQLite with FTS5 text search |
| Speech to text (V2) | faster-whisper |
| Text to speech (V2) | Piper |
| Wake word (V3) | openWakeWord |
| Web/feed reading | trafilatura + feedparser (SSRF-guarded fetch in `webread.py`) |
| Documents/RAG | pypdf + stdlib OOXML/EPUB extraction into an FTS5 chunk index (`documents.py`) |
| Semantic memory | optional embeddings endpoint (`semantic.py`, graceful fallback to FTS5) |
| External tools | MCP bridge over stdio (`mcp_bridge.py`); approval-gated unless read-only |
| Departments (Mission Control) | `planning.py` (missions, executive plan, risks), `research.py` (cited reports), `knowledge.py` (record graph), `analytics.py` (forecasts/anomalies/scenarios), `textintel.py` (meeting/text analysis), `engineering.py` (calculators + OpenSCAD generation), `codeintel.py` (codebase scan), `integrity.py` (SHA-256 baselines), `sysmon.py` (psutil status + security audit), `workflows.py` (validated step runs + schedules), `home.py` (Home Assistant REST), `browserops.py` (optional Playwright) — all behind the same approval/safety gates |
| Operating-partner divisions | `personal.py` (goals/habits/commitments/dates/conflicts/performance), `finance.py` (cash picture, budgets, subscriptions, anomalies, forecasts), `opportunities.py` (scoring, briefs, deadline alerts), `reputation.py` (brands, mentions, impersonation flags), `negotiation.py` (thresholds, offer comparison, simulation), `legal.py` (clause scan, matters, audit prep), `twin.py` (digital-twin simulation/variance), `business.py` (pipeline, suppliers, operations report), `education.py` (skill gaps, learning paths, study), `science.py` (hypotheses, feasibility, reproducibility), `health.py` (organisational logs/trends, non-diagnosis guardrail), `cyber.py` (phishing, inventory, backup verification, incident correlation), `projectowner.py` (stall detection, recovery, closure), `proactive.py` (cross-register alerts with 20h notification dedupe), `decisions.py` (counterfactual EV engine), `collab.py` (multi-lens review panels, evidence packs), `evolution.py` (reliability/completion/dependency reporting, approval-gated test runs) — register persistence via the generic `_reg_*` helpers in `db.py` (column-filtered inserts/updates); endpoints delegate to the tool layer so gating, previews and logging are identical for chat and UI |
| OMEGA Governance, Safety & Autonomous Systems | `governance.py` + `safety.py` + `robotics.py` from `docs/JARVIS_OMEGA_Master_Architecture.pdf`: four-level command classification over the whole tool registry (§36), an independent safety control plane (§27) whose normal/safe/emergency-stop modes gate every `execute_tool` call and the direct-DB HTTP task/mission/asset endpoints (engaging is immediate, release is Sir-approval-gated, engaging the stop halts active robot missions), manufacturer interlock register with recorded physical tests, fail-safe procedures and a derived safe-shutdown checklist, the §40 capability register with honest states (unconfigured search `temporarily_unavailable`; robotics hardware and AR/VR `proposed`), execution-transparency reporting from the live tool log (§37), the agent-conflict register with escalation (§38), controlled-improvement proposals gated on approval references (§§21–22), and the autonomous-systems core (§16) — robot register with honest connection states, telemetry with battery/staleness faults, mission state machine with safe-stop/return-to-base and fleet zone-conflict detection. No robot SDK/device is connected; missions on unconnected robots can never start. Registers: `safety_state`, `safety_interlocks`, `robots`, `robot_missions`, `agent_conflicts`, `improvement_proposals`. Roadmap and stage states: `docs/OMEGA_ROADMAP.md` |
| Prompt Library v2 & Billionaire 2027 | `agentframework.py` + `wealth.py` + `lifeops.py` + `contentwork.py` from `docs/JARVIS_Omega_Prompt_Library_v2.pdf` and `docs/BILLIONAIRE_2027_Wealth_Charter.pdf`: agent-builder framework (operating principles, 7-stage protocol, L1–L4, memory governance) bound into every prompt; 18 specialist mega-prompts seeded as agent definitions mapped to existing divisions; 100-point scorecard with security override; technology-candidate register (none adopted); opportunity radar/scoring/four-gates, grant office (draft-only), commercialisation assessments and the five-dashboard wealth command centre with the target currency explicitly unconfirmed; life/content workbench (pricing, CV gaps, household/meals, itineraries, meetings, email triage, hooks/editing/repurposing). Registers: `agent_definitions`, `agent_evaluations`, `tech_evaluations`, `pricing_analyses`, `job_applications`, `household_items`, `meal_plans`, `itineraries`, `meetings`, `meeting_actions`, `wealth_opportunities`, `wealth_positions`, `wealth_target`, `commercialisation_assessments`, `business_transactions` (per-business measurement ledger; ITECH GROUPS NIGERIA measured per currency from an honest zero). Sir-confirmed target: USD 1 billion by 2027-12-31. Audit/roadmap: `docs/PROMPT_LIBRARY_WEALTH_ROADMAP.md`; go-live checklist: `docs/GO_LIVE_2027.md` |
| Strategic Intelligence Institute | `intel.py` — the first-class investigative division from `docs/JARVIS_Strategic_Investigative_Intelligence.pdf`: six bureaus, lawful-subject gate (public subjects only), seven-class evidence ledger with source-independence counting, contradiction tracking, deterministic confidence calibration, §12 dossier assembly, independent verification (different role) before approval-gated publication, append-only correction history, foresight watchlist, Personal Strategic Advantage Engine, and a live command-centre dashboard. Registers: `investigations`, `evidence_items`, `intel_sources`, `intel_products`, `intel_watch_topics`, `advantage_positions`. Products export to printable HTML in the approved `intel-exports/` folder (no PDF library bundled); web-search evidence collection stages hits as unverified for human classification; a weekly strategic digest is scheduler-generated. All divisions' communication follows Sir's protocol in `docs/COMMUNICATION_PROTOCOL.md` — appended to every system prompt (`core_prompt.COMMUNICATION_PROTOCOL`), with structured what/why/how dossiers, material-gap follow-up questions, structured recommendations and briefing `recommended_actions`. Sir's Intelligence Reporting Standard (`docs/REPORTING_STANDARD.md`) is appended to every prompt likewise (`core_prompt.REPORTING_STANDARD`): findings before technical records, explained numbers, fit-for-purpose case formats, consolidated executive briefings — enforced structurally by dossier `judgement`/`risk_assessment` sections, the weekly `judgement`, and briefing `decisions_for_sir` |
| Breaking news | `news.py`: scheduled SSRF-guarded RSS/Atom polling (`webread.fetch_feed_entries`), URL dedupe, breaking heuristics, notifications + briefing section; local loop or secret-guarded `/api/cron/tick` on web deploys |
| Learning loop | `learning.py`: reply feedback, memory-use counters on recall, weekly evidence-based self-review saved to `learning_reviews`; proposals stay advisory until Sir approves tasks |
| Access | PWA (`manifest.webmanifest` + `service-worker.js`): installable, offline shell cache, API never cached, offline chat queue flushed on reconnect. Security headers + CSP + auth lockout in `security.py`/`main.py` middleware |
| Secure storage | `storage.py`: local-first vault model — SQLite WAL live store in the 0700 data dir, secrets in 0600 files outside the DB/Git, plain local backups for fast restore, AES-256-GCM encrypted backups (PBKDF2, passphrase from env/0600 file only — never tool arguments or logs) as the sole off-machine form, live storage report (integrity/permissions/backup generations/disk). Full design + Sir's 3-2-1 procedure: `docs/STORAGE.md`. Cloud mode (`/tmp/jarvis-data`) is documented as a viewer, not the vault; PostgreSQL migration path runs through `db.py` when concurrency ever demands it |

Check licences before any commercial use. The maintained Piper project is GPL-3.0, voice models have their own terms, and openWakeWord's ready-made models are limited to non-commercial use.

## Data model

| Table | Main fields |
|---|---|
| messages | id, session_id, role, content, created_at |
| memories | id, category, content, source, status, updated_at |
| projects | id, name, objective, status, next_action, updated_at |
| decisions | id, project_id, decision, reason, created_at |
| reminders | id, text, due_at, state, recurrence ('', daily, weekly) |
| tool_log | id, tool, input, result, approved, created_at |
| priorities | id, position (1-3 unique), title, project_id, updated_at |
| email_drafts | id, to_addr, subject, body, status (draft/sent), created_at, updated_at |
| document_chunks | id, path, chunk_index, text, heading, created_at (FTS5 mirrored in documents_fts) |
| tasks | id, title, details, project_id, due_at, priority, status (open/in_progress/done/cancelled) |
| missions / mission_steps | id, title, objective, specialist, project_id, status / mission_id, title, specialist, detail, due_at, status, position |
| workflows / workflow_runs | id, name (unique), description, definition JSON (steps, schedule), enabled / workflow_id, status, result JSON |
| contacts | id, name, email, phone, organization, notes |
| assets / asset_events | id, name, kind, location, status, telemetry JSON, maintenance_due_at / asset_id, event_type, message, telemetry JSON, status |
| research_reports | id, title, question, report JSON (findings, evidence, gaps) |
| knowledge_links | id, source_kind, source_id, source_label, relation, target_kind, target_id, target_label (unique per triple) |
| file_snapshots | path (PK), scope, sha256, size, modified_at — integrity baselines by folder scope |
| news_items | id, url (unique), title, source, summary, published_at, fetched_at, is_breaking, seen |
| security_events | id, kind (auth_lockout, origin_rejected…), detail, created_at |
| feedback | id, message_id, rating (1/-1), note, created_at |
| learning_reviews | id, report JSON, created_at |
| memories (+use_count, last_used_at) | recall counters feeding the learning loop |

Backups are dated SQLite files under `data/backups/` (online backup API);
deleted files move to `data/trash/` instead of being erased.

## Rules

- Safety is enforced in code, not only in the prompt.
- Secrets live in a `.env` file or the Windows Credential Manager, never in the database or prompt.
- Each request sends a short core prompt plus only the relevant memories and project notes. The full charter is too long to send well to an 8B model every time.
- Times are stored in UTC and shown in Africa/Lagos.
