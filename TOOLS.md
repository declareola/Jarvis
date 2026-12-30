# Tools and Permissions

| Tool | Version | Input | Approval |
|---|---|---|---|
| search_web | 1 | query | No |
| read_file | 1 | path | No, approved folders only |
| write_file | 1 | path, content | Yes |
| set_reminder | 1 | text, time | Confirm time |
| update_reminder (internal API only) | 1 | reminder id, fields | Yes |
| delete_reminder (internal API only) | 1 | reminder id | Yes |
| save_memory | 1 | category, content | No, but shown to Sir |
| update_project | 1 | project, fields | Yes |
| get_calendar | 2 | date range | No |
| read_email | 2 | search query | No |
| draft_email | 2 | to, subject, body | No |
| send_email | 3 | draft id | Always |
| run_command | Not planned | | |
| control_smart_home | Not planned | | |

## Contract for every tool

- Returns `ok`, `data` and `error`.
- Has a timeout budget. External HTTP calls use hard HTTP timeouts. Local mutating handlers run synchronously so a write cannot continue after the response; an over-budget real result carries a warning.
- Rejects unknown or missing inputs.
- Writes a log entry with the real result.
- A failure is reported to Sir, never filled in by the model.

## Web search

Pick one provider with a free tier or a self-hosted SearXNG. Confirm current limits before choosing.
