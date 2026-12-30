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
