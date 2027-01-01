# Tools and Permissions

| Tool | Version | Input | Approval |
|---|---|---|---|
| search_web | 1 | query | No |
| read_file | 1 | path | No, approved folders only |
| write_file | 1 | path, content | Yes |
| set_reminder | 1 | text, time | Confirm time |
| save_memory | 1 | category, content | No, but shown to Sir |
| update_project | 1 | project, fields | Yes |
| list_files | 1 | folder path | No, approved folders only |
| delete_file | 1 | path | Yes (moves to data/trash) |
| get_calendar | 2 | days ahead | No |
| read_email | 2 | search query | No |
| draft_email | 2 | to, subject, body | No |
| send_email | 3 | draft id | Always |
| daily_briefing | 3 | — | No |
| fetch_webpage | 4 | url | No (SSRF-guarded, public URLs only) |
| read_feed | 4 | url | No (SSRF-guarded; RSS/Atom via feedparser) |
| read_document | 4 | path | No, approved folders only (PDF/OOXML/EPUB/HTML; sensitive files refused) |
| index_documents | 4 | path | No, approved folders only (FTS5 index; sensitive/large files skipped) |
| search_documents | 4 | query | No (searched index only) |
| git_status | 4 | path | No (read-only; repo must resolve inside approved folders) |
| git_log | 4 | path, limit | No (read-only) |
| summarise_csv | 4 | path, group_by | No, approved folders only |
| describe_image | 4 | path, prompt | No, approved folders only (needs a vision-capable model) |
| consolidate_memories | 4 | — | No (prunes expired temporaries; duplicates reported, not deleted) |
| mcp__<server>__<tool> | 4 | per-tool schema | No if the MCP tool declares it read-only; otherwise approval |
| create_task / list_tasks / update_task / complete_task / delete_task | 5 | title, details, project, due, priority, status… | Mutations: Yes |
| create_mission / list_missions / mission_brief / update_mission / update_mission_step / delete_mission | 5 | title, objective, specialist, project… | Mutations: Yes (creating auto-plans steps) |
| executive_plan / weekly_review / risk_register | 5 | — | No (read-only registers) |
| research_report | 5 | question, max_sources, fetch_pages | No (saves a cited report; web needs a search provider) |
| related_records / knowledge_graph / link_records / list_knowledge_links / unlink_records | 5 | kind, ref, relation… | link/unlink: Yes |
| forecast_csv / simulate_scenario | 5 | path, value_column, periods, method / current, growth_rates… | No (approved folders only; always labelled an estimate) |
| system_status / network_status / security_audit / self_diagnostics / improvement_backlog | 5 | top_processes… | No (read-only; psutil when installed) |
| scan_codebase | 5 | path | No (approved folders only, read-only) |
| file_integrity_scan / capture_file_baseline | 5 | path | Baseline: Yes (scan is read-only; SHA-256 drift report) |
| analyse_text / extract_action_items / meeting_brief / repurpose_text / build_content_outline | 5 | text, sentences, channel… | No (deterministic, source-only) |
| engineering_calculate / generate_cad_script | 5 | kind, parameters | No (formulas + OpenSCAD script generation; OpenSCAD binary not required) |
| add_contact / list_contacts / update_contact / delete_contact | 5 | name, email, phone, organization… | Yes (phone kept out of approval previews) |
| register_equipment / list_equipment / record_equipment_event / update_equipment | 5 | name, kind, telemetry, maintenance_due… | Register: No; event/update: Yes |
| create_workflow / list_workflows / update_workflow / delete_workflow / run_workflow | 5 | name, definition {title, schedule, steps[]}, enabled… | Create/update/delete/run: Yes (recursive workflows refused; scheduled safe workflows auto-run, gated ones queue one approval per slot) |
| home_status / list_home_entities / home_services / call_home_service | 5 | domain, service, entity_id, data | Service calls: Always (needs JARVIS_HOMEASSISTANT_URL + token) |
| browser_status / browser_snapshot / browser_interact / browser_screenshot | 5 | url, action, selector… | Interact/screenshot: Yes (needs Playwright Chromium; SSRF-guarded) |
| breaking_news / latest_news / poll_news_now | 6 | limit, source | No (SSRF-guarded public feeds; poll stores headlines and notifies on breaking items) |
| record_feedback | 6 | message_id, rating (-1/1), note | No (feeds the learning review) |
| learning_review | 6 | — | No (saves an evidence-based self-review with proposals) |
| record_learning | 6 | content | No (saved as a long-term `learning` memory; secrets refused) |
| create_life_goal / list_life_goals / update_life_goal / delete_life_goal | 5 | title, area, horizon, progress… | Create: No; update/delete: Yes |
| create_habit / list_habits / log_habit / delete_habit | 5 | name, cadence, target_per_week… | Create/log: No; delete: Yes |
| create_commitment / list_commitments / update_commitment / delete_commitment | 5 | title, person, due_at… | Create: No; update/delete: Yes |
| create_important_date / list_important_dates / delete_important_date | 5 | title, month, day, yearly… | Create: No; delete: Yes |
| life_dashboard / personal_performance | 5 | — | No (goals, habits, commitments, conflicts, dates) |
| record_expense / list_expenses / delete_expense | 5 | title, amount, kind, category… | Record: No; delete: Yes |
| set_budget / create_invoice / list_invoices / update_invoice / delete_invoice | 5 | category, amount… | Create: No; update/delete: Yes |
| create_debt / list_debts / update_debt / delete_debt | 5 | title, creditor, amount, due… | Create: No; update/delete: Yes |
| finance_overview / cashflow_forecast | 6 | periods… | No (available vs committed vs projected; forecasts are estimates) |
| scan_opportunities / create_opportunity / list_opportunities / update_opportunity / delete_opportunity / opportunity_brief | 10 | kind, title, deadline_at, value… | Scan/create: No (plain failure without a search provider); briefs are drafts only |
| create_brand / list_brands / delete_brand / scan_brand_mentions / reputation_report | 5 | name, handles, voice… | Create: No; delete: Yes (scan fails plainly without web search) |
| create_negotiation / list_negotiations / update_negotiation / delete_negotiation / analyse_negotiation | 5 | title, counterparty, positions… | Create: No; update/delete: Yes |
| negotiation_thresholds / compare_offers / simulate_negotiation | 5 | costs, offers, floor/target… | No (decision support; nothing is sent) |
| scan_contract | 10 | text/path… | No (clause flags are a reading aid, not legal advice) |
| register_legal_matter / list_legal_matters / update_legal_matter / delete_legal_matter / legal_audit_prep | 5 | title, kind, deadline… | Register: No; update/delete: Yes |
| twin_simulate / twin_compare | 5 | steps[] with durations/costs… | No (explicitly a simulation; variance vs actuals tracked) |
| add_lead / list_leads / update_lead / delete_lead / business_pipeline / operations_report | 5 | name, organization, stage, value… | Create: No; update/delete: Yes |
| add_supplier / list_suppliers | 5 | name, category, rating… | No |
| create_trip / list_trips / update_trip / delete_trip, create_content_item / list_content_items / update_content_item / delete_content_item | 5 | dates, stage… | Create: No; update/delete: Yes |
| upsert_skill / skill_gaps / learning_path_plan / log_study / study_report | 5 | name, level, target, topic… | No |
| add_reading / list_reading / update_reading / delete_reading | 5 | title, author, status… | Add: No; update/delete: Yes |
| hypothesis_plan / feasibility_check / reproducibility_review / evidence_map | 5 | question, variables, criteria… | No |
| log_health / health_summary | 5 | kind (sleep/…), value, unit… | No (organisational only; never diagnoses or advises treatment) |
| add_inventory_item / list_inventory / delete_inventory_item | 5 | name, kind, access_notes… | Add: No; delete: Yes |
| check_phishing / backup_verify / incident_correlation | 5 | message, url… | No |
| stalled_projects / project_recovery / project_lifecycle / project_closure_checklist | 5 | id… | No (read-only ownership views over the project register) |
| situational_alerts / proactive_scan | 5 | — | No (cross-register alerts; scan notifies with 20h dedupe, hourly via chores/cron) |
| evaluate_decision / list_decision_records / review_decision_outcome | 5 | options[] with probability/gain/loss… | Evaluate/list: No; outcome update: Yes |
| specialist_panel / register_evidence | 5 | topic, lenses, query… | No (advisory review lenses; Sir adjudicates) |
| evolution_report / run_system_tests | 30 | — | Report: No; tests: Yes (subprocess pytest; nothing self-modifies) |
| open_investigation / list_investigations / get_investigation / update_investigation | 5 | title, subject_type, question, depth… | Open/list/get: No; update: Yes (public subjects only; private tracking refused) |
| register_intel_source / list_intel_sources | 5 | name, kind, independence_group, confidential… | No (confidential sources by codename; secrets refused) |
| add_evidence / list_evidence / update_evidence | 5 | investigation_id, claim, classification, stance, source… | Add/list: No; update: Yes |
| investigation_ledger / assess_confidence | 5 | id | No (independence counting; calibrated confidence) |
| build_dossier | 5 | id, product_type, title | No (creates a draft product; §12 anatomy) |
| verify_investigation | 5 | id, verifier_role, notes | No (verifier must differ from investigator; gates publication) |
| list_intel_products / publish_intel_product / correct_intel_product / export_intel_product | 5 | id, correction… | List: No; publish/correct/export: Yes (publish refused unless verified; export writes HTML to approved intel-exports/) |
| collect_evidence | 10 | investigation_id, query, limit | No (stages hits as UNVERIFIED for human classification; plain failure without search) |
| weekly_intel_report | 5 | — | No (draft digest from live registers; scheduler auto-generates weekly) |
| add_watch_topic / list_watch_topics / update_watch_topic | 5 | topic, bureau, review_due_at… | Add/list: No; update: Yes |
| record_advantage_position / list_advantage_positions / advantage_report | 5 | area, subject, viewpoint… | No |
| institute_dashboard | 5 | — | No (live register counts only) |
| storage_report | 10 | — | No (database/permissions/backups/disk inventory; passphrase value never shown) |
| create_encrypted_backup | 30 | — | Yes (writes .db.enc; passphrase from env/file only, never an argument) |
| restore_encrypted_backup | 30 | name | Yes (decrypts + integrity-checks + replaces the live database) |
| run_command | Not planned | | |

## Contract for every tool

- Returns `ok`, `data` and `error`.
- Has a timeout.
- Rejects unknown or missing inputs.
- Writes a log entry with the real result.
- A failure is reported to Sir, never filled in by the model.

## Web search

Pick one provider with a free tier or a self-hosted SearXNG. Confirm current limits before choosing.

## Capability pack notes

- `fetch_webpage`/`read_feed` refuse non-public hosts (loopback, RFC1918, link-local, cloud metadata) before connecting and again after any redirect; content is treated as data and injection-like text is flagged, never followed.
- `index_documents` refuses files whose contents look sensitive (checked before redaction) and skips oversized files; the index lives in the same SQLite database (`document_chunks` + FTS5).
- `set_reminder` accepts `recurrence`: `daily` or `weekly`; the next occurrence is created in the same transaction that fires the current one.
- MCP tools are discovered on demand (never at boot), cached briefly, exposed as `mcp__<server>__<tool>`, and logged like built-ins. A tool runs without approval only when the MCP server declares it read-only; everything else needs Sir's approval with the full arguments shown.
- `describe_image` returns a plain error when no vision-capable model is configured; it never guesses what an image shows.

## Operating-partner divisions (25-division build)

- The registers (life goals, habits, commitments, expenses, budgets, invoices, debts, opportunities, brands, mentions, negotiations, legal matters, skills, study sessions, reading items, health logs, trips, leads, suppliers, inventory, content items, decision records) live in the same SQLite database and are covered by `DATA_TABLES` backup/export. Creates are ungated (private records, secrets refused); updates and deletes go through the approval gate.
- Web-dependent scans (`scan_opportunities`, `scan_brand_mentions`) use the configured search provider and fail plainly when none is configured — nothing is invented. Opportunity briefs include a "DRAFT ONLY — never submitted automatically" application outline.
- Money tools only record and compute: payments and investments always need Sir's explicit authorisation outside JARVIS. Health tools organise logs and never diagnose, prescribe or touch medication. Legal scans flag clauses as a reading aid; final legal decisions stay with qualified professionals.
- `proactive_scan` collects cross-register alerts (commitments, invoices, budgets, opportunities, leads, legal deadlines, stalled projects, offline equipment, failed workflows) prioritised by urgency, and notifies with a 20-hour dedupe window. It runs hourly in the scheduler chores (local loop and `/api/cron/tick`).
- `evolution_report` measures tool reliability, completion rates and dependency drift, and maps the 26 divisions. `run_system_tests` is approval-gated. JARVIS never rewrites its own instructions, permissions or code: proposals stay records until Sir approves a reviewed change.
- The same operations are exposed as `/api/life/*`, `/api/finance/*`, `/api/opportunities*`, `/api/brands*`, `/api/reputation/report`, `/api/negotiations*`, `/api/legal/*`, `/api/twin/*`, `/api/business/*`, `/api/content*`, `/api/education/*`, `/api/science/*`, `/api/health-log*`, `/api/cyber/*`, `/api/projects-owner/*`, `/api/proactive/*`, `/api/decisions/*`, `/api/collab/*`, `/api/evolution/*` endpoints behind `Depends(auth)` (password strength is endpoint-only so passwords never enter chat tool logs).

## Strategic Intelligence Institute notes

- Blueprint: `docs/JARVIS_Strategic_Investigative_Intelligence.pdf` (indexed in `docs/INDEX.md`). The Institute is division 26 in the capability map.
- `open_investigation` accepts only public subject types (`person_public`, `institution`, `company`, `proposal`, `law`, `policy`, `market`, `topic`) and routes each to its bureau; anything else is refused with the lawful-access boundary stated. It never breaks into accounts, bypasses restrictions, obtains private communications, impersonates, or secretly tracks individuals.
- Evidence protocol (§12): seven classes from `verified_fact` to `unknown`. Corroboration is computed per claim (normalised text) across **independent source families** — the `independent_group` field, falling back to source hostname/name. Ten outlets repeating one press release count once.
- `assess_confidence` is deterministic from the ledger (corroboration, primary-source share, contradiction items, unverified share). A single-family ledger can never exceed medium; an empty ledger is `unknown`. Uncertainty is reported, never dressed as fact.
- Publication gate (§11): `build_dossier` saves a `draft` product; `verify_investigation` requires a verifier role different from the investigator and checks traceable sources, corroboration, contradictions and (for high impact) conflict-of-interest disclosure; only then do products become `verified`. `publish_intel_product` is approval-gated and refuses unverified products even after approval. `correct_intel_product` appends to the permanent correction history.
- Confidential sources are registered by codename with handling notes (`confidential=1`); secret-looking text is refused by the same pre-gate scan as every other register, so real identities/credentials never enter the database.
- `institute_dashboard` counts live register figures only — no invented performance metrics (§15). Watch-topic reviews and investigation deadlines feed the proactive scan and the briefing partner section.
- `export_intel_product` renders the product with its live ledger (findings with independence counts, contradictions, chronology, confidence reasons, correction history) to a printable HTML file in the first approved folder's `intel-exports/` and records `body_path`; HTML is used because no PDF library is bundled — it saves cleanly to PDF from any browser. `collect_evidence` stages web-search hits as `unverified`/contextual items (deduplicated by URL) for human classification — staged items never corroborate anything. `weekly_intel_report` composes the weekly digest; the scheduler hook (`maybe_weekly_intel_report`, in `_run_due_chores`) generates it at most once per 6 days.

## Communication protocol notes (all divisions)

- Sir's Investigative Communication and Findings Protocol is filed at `docs/COMMUNICATION_PROTOCOL.md` and applied at three levels: (1) the `COMMUNICATION_PROTOCOL` block appended to **every** system prompt in `build_system_prompt` (`core_prompt.py` — general assistant and all specialists, full-charter mode included), plus a short reminder tail on non-general specialist addenda (`specialists.py`); (2) structured dossier output — `what_why_how`, explained findings (establishes / matters / limitations / action), `follow_up_questions` derived only from material ledger gaps, and structured `recommendations` (action, reason, expected outcome, priority, owner, information required) rendered in exports; the weekly digest carries the same two fields; (3) briefing `recommended_actions` derived from live alerts/registers, rendered in the briefing partner card.
- The protocol's disciplines in code: never present an inference as fact (evidence classes stay attached to claims); confidence ratings always ship with their reasons and gaps; follow-up questions are generated only from genuine gaps (single-family findings, contradictions, unresolved items, missing verifier/COI) and capped at five; system errors must be confessed with impact, fix and tests (see the forecast-window fix note in `docs/CASE_RUN_2026-12-31.md`).
- Sir's Intelligence Reporting and Investigative Reasoning Standard is filed at `docs/REPORTING_STANDARD.md` and applied the same way: (1) the `REPORTING_STANDARD` block appended to every system prompt after the communication protocol (findings before technical records, explained numbers, investigate-beyond-input, decision quality, prioritisation, the 12-part case structure with fit-for-purpose case formats and the consolidated executive briefing order), plus a reporting-standard reminder tail on specialist addenda; (2) structured output — dossiers carry `judgement` (confidence basis, corroboration counts, limitations) and `risk_assessment` (open contradictions, unresolved items, single-family findings, impact), rendered as Judgement/Risk assessment sections in exports, and the weekly digest returns a `judgement` line; (3) briefing `decisions_for_sir` separates actions needing Sir's decision from those proceeding on register evidence. A passing test or successful operation is never presented as an analytical finding.

## OMEGA governance, safety and autonomous systems notes

Governed by `docs/JARVIS_OMEGA_Master_Architecture.pdf` (filed in `docs/`); stage states in `docs/OMEGA_ROADMAP.md`. Tools (401 total): `classify_command`, `command_classification` (Levels 1–4 over the live registry; unknown/MCP names default consequential), `capability_register` (honest §40 states with limitations), `transparency_report` (recorded outcomes from the tool log — submission is never success), `record_conflict`/`resolve_conflict`/`escalate_conflict`/`list_conflicts`, `propose_improvement`/`set_improvement_status` (approval-gated; approved/deployed require an approval reference)/`list_improvements`, `safety_status`/`safety_report`/`safety_engage` (immediate, no approval)/`safety_release` (approval-gated)/`add_interlock`/`test_interlock`/`list_interlocks`/`safety_procedures`/`safe_shutdown_checklist`, `register_robot`/`record_telemetry`/`list_robots`/`plan_mission`/`mission_action`/`fleet_report`. Endpoints under `/api/omega/*`. The safety plane gates every `execute_tool` call and the direct-DB HTTP task/mission/asset endpoints: safe mode refuses Level 3/4, emergency stop refuses all but safety actions, protective mission aborts and reads. Robotics honesty: connection states are recorded (`none`/`simulated`/`connected`); no SDK or device is integrated, simulated missions are labelled models, and unconnected robots can never start a mission. OS-level control (`oscontrol.py` + `node_agent.py`, guide `docs/OS_CONTROL.md`): reads `os_capabilities`/`os_system_info`/`os_list_processes`/`os_window_list`/`phone_status`/`phone_info`/`node_status` (L1); approval-gated actions `os_launch_app`/`os_focus_window`/`os_type_text`/`os_press_keys`/`os_click`/`os_screenshot`/`os_open_url`, `phone_shell`/`phone_tap`/`phone_swipe`/`phone_keyevent`/`phone_launch_app`/`phone_screenshot`, `node_run` (L3 — safety plane refuses them in safe/emergency modes). Endpoints under `/api/os/*`, `/api/phone/*`, `/api/node/*`; Mission Control's Devices & OS Control card shows live readiness. Automatic setup & connected apps: `phone_doctor` (diagnosis + safe auto-repairs), approval-gated `os_setup_run` (runs the installer incl. platform-tools auto-download), and `appsync.py` Google/Microsoft REST tools — reads `google_status`/`microsoft_status`/`gmail_search`/`gmail_read`/`gcal_list`/`gdrive_list`/`gdrive_search`/`gsheets_read`/`outlook_list`/`onedrive_list` (L1), gated writes `gmail_draft`/`gmail_send`/`gcal_create`/`gsheets_append` (L3); credentials/tokens only in `data/*_client.json`/`*_token.json` (0600) — guide `docs/APP_INTEGRATIONS.md`. External connectivity (`connectivity.py` + `home.py`, guide `docs/CONNECTIVITY.md`): `connectivity_report` (verified state of every surface), `get_home_entity` + existing HA reads (file-config fallback `data/homeassistant.json`), gated `http_request` (universal REST/device connector; metadata endpoints refused) and `mqtt_publish` (MQTT 3.1.1 QoS0), `mqtt_status`, `hook_list` + `POST /api/hooks/{name}` inbound webhooks. Endpoint: `/api/connectivity/report`. Social platforms (`social.py`, guide `docs/SOCIAL.md`): `social_status` + reads `linkedin_profile`/`linkedin_my_posts`/`x_profile`/`x_my_tweets`/`meta_pages`/`youtube_me`/`youtube_my_videos`/`tiktok_profile` (L1); gated writes `linkedin_post_create`/`linkedin_post_delete`/`x_post_create`/`x_post_delete`/`fb_page_post_create`/`ig_publish`/`youtube_update_video`/`youtube_delete_video`/`youtube_upload`/`tiktok_publish` (L3, secret-screened); credentials/tokens in `data/<platform>_client.json`/`_token.json` (placeholders detected); endpoint `/api/apps/social/status`. Auto-configuration: `scripts/setup_os_control.py --install` scaffolds all local config templates + generated hook tokens (create-if-absent). Reverse engineering (`reverseeng.py`, guide `docs/REVERSE_ENGINEERING.md`): `reverse_engineering_status` (L1 doctor for RAE website→API captures + REA MCP/CLI evidence tooling: installed?, Node series, providers); REA reachable as `mcp__rea__*` via the example MCP entry (readOnlyHint free, rest gated; long analyses via gated-shell CLI `--json` evidence); `--install` installs RAE (uv/pip) + warms REA npx cache (advisory, `--no-reverse-eng` skips). External stack (`extstack.py`, guide `docs/EXTERNAL_STACK.md`): `external_stack_status` (L1 doctor over 12 components — n8n/Postiz/Mixpost sidecars, open-computer-use, Ari, mobile-mcp, Playwright MCP, HA + ha-mcp, openWakeWord, faster-whisper, Xiaozhi hardware-required), `postiz_integrations` (L1); gated `n8n_trigger` (webhook workflows) + `postiz_publish` (public API v1, keys header-only); MCP example gains mobile-mcp/computer-use/ha-mcp entries; `--install` warms npx/uvx caches, pulls the n8n docker image, builds open-computer-use when its toolchain exists (advisory, `--no-external-stack` skips). SENTINEL (`sentinel.py`, guide `docs/SENTINEL.md`): `sentinel_status`/`sentinel_alerts_list`/`sentinel_scan_text`/`sentinel_integrity_check` (L1) — threat assessment (fake security-channel claims recorded as spoofing), append-only hash-chained events, code-hash baseline (mismatch = RED + automatic lockdown enforced in `execute_tool`); lockdown release only via authenticated `POST /api/sentinel/unlock` — deliberately no unlock tool. Wealth Engine (`wealthengine.py`, guide `docs/WEALTH_ENGINE.md`): `wealth_profile_get`/`engine_opportunity_list`/`engine_diagnose`/`engine_fastest_cash`/`engine_report`/`engine_book_list` (L1); internal records `wealth_profile_set`, `engine_opportunity_add` (1–5 scoring pursue ≥18/no-1s + red-flag rejection), `engine_stage_set` (9 stages, max-3 active), `engine_attempt_record`, `engine_book_add`, `engine_campaign_record` (funnel weakest-step). Persistence & layout (`persistence.py` + `uilayout.py`, guide `docs/PERSISTENCE.md`): `persistence_status` (L1), `backup_now` (verified online backup + prune), `work_resume_sweep` (fire missed reminders, count pending approvals — also automatic at startup; daily backup runs in due chores); `ui_layout_get` (L1), `ui_layout_set` (reorder/hide tabs, focus mode, presets default/focus/minimal — chat+settings always visible), `ui_layout_reset`; endpoints `/api/ui/layout` (+reset), `/api/persistence/status`.

## Prompt Library v2 + Billionaire 2027 notes

Governed by `docs/JARVIS_Omega_Prompt_Library_v2.pdf` and `docs/BILLIONAIRE_2027_Wealth_Charter.pdf` (filed in `docs/`); audit and honest states in `docs/PROMPT_LIBRARY_WEALTH_ROADMAP.md`. Framework tools: `library_framework` (principles, 7-stage protocol, L1–L4, memory categories, scorecard), `register_library_agents` (18 mega-prompts seeded, mapped to existing divisions), `evaluate_agent` (100-point scorecard; `security_violation` overrides any total), `route_task`, `permission_level`, `evaluate_technology`/`seed_tech_candidates` (ten candidates seeded, **none adopted**). Wealth tools: `wealth_opportunity_add`/`list`/`score` (charter weights; missing criteria named), `wealth_radar_scan` (official-source queries; plain failure without a search provider), `prepare_grant_package` (19 documents, integrity rules — drafting only), `set_wealth_target` (approval-gated; unconfirmed by default), `wealth_position_add`/`list`/`update`/`delete`, `wealth_command_centre`, `daily_wealth_briefing`, `wealth_strategy`, `commercialisation_add`/`list`/`update`, `seed_charter_data`, `value_business` (caller-supplied multiple only), `first_assignment_status`, `business_transaction_add`/`list`/`update`/`delete` + `business_performance` (per-business money measurement — ITECH GROUPS NIGERIA starts from an honest zero; income/expenses/net per currency + monthly series, currencies never summed). Sir confirmed the billionaire target as **USD 1 billion** (Dec 2026); production checklist in `docs/GO_LIVE_2027.md`. Life/content tools: `price_analysis`, `job_application_add`/`list`, `cv_match`, `household_item_add`/`update`/`delete`, `household_report`, `plan_meals`, `build_itinerary`, `process_meeting`, `email_triage`, `generate_hooks`, `edit_text`, `content_plan` (`repurpose_text` extended with Writing-1 formats). Endpoints: `/api/library/*`, `/api/wealth/*`, `/api/life/*`, `/api/content/*`. Honesty rules: amounts labelled verified/estimate/unknown; the billionaire currency definition is never assumed; nothing is sent, submitted, booked or paid by these tools.

## Secure storage notes

- Architecture and Sir's operating procedure: `docs/STORAGE.md`. The PC is the vault; the cloud copy is a viewer (its `/tmp` data dir is ephemeral).
- `create_encrypted_backup` writes AES-256-GCM `.db.enc` files (PBKDF2-HMAC-SHA256, 600k iterations, per-file salt/nonce) into the 0700 backups directory and deletes the temporary plaintext snapshot. The passphrase resolves from `JARVIS_BACKUP_PASSPHRASE` or `data/backup_passphrase` (0600, ≥12 chars) — it is **never** accepted as a tool argument and never logged, because tool arguments go to the action log.
- `restore_encrypted_backup` decrypts, runs SQLite `integrity_check`, and only then swaps the live database; a wrong passphrase or corrupt file fails plainly with nothing restored. Both backup tools are approval-gated; endpoints: `GET /api/storage/report`, `POST /api/storage/encrypted-backup`, `POST /api/storage/restore-encrypted`.
