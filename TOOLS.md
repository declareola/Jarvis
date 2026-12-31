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
