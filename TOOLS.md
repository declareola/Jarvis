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
| run_command | Not planned | | |
| control_smart_home | Not planned | | |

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
