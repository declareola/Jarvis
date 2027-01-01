# Operations Command — proactive daily execution, reports, offline sync

Sir's standing directive, built into JARVIS (`ops.py`, core-prompt rule 15):
JARVIS runs as a proactive, persistent operations system — not a passive
chatbot. It maintains a central register of every project and task, works the
cycle **IDENTIFY → PRIORITISE → PLAN → EXECUTE → VERIFY → DOCUMENT → REPORT →
CONTINUE**, delivers **07:00 and 19:00 WAT reports every day**, keeps working
**offline** with automatic synchronisation on reconnect, monitors deadlines
and obstacles proactively, and shows it all on an operations dashboard.
Every figure comes from recorded rows — planned work is never reported as
completed, and nothing is claimed without evidence.

## The central register

Projects (`projects`) and tasks (`tasks`) carry the directive's full field
set, extended by the Operations Command (existing databases are migrated in
place; original deadlines are backfilled so history starts honestly):

| Field | Project | Task |
|---|---|---|
| Objective / execution plan | `objective`, `plan` | `details` |
| Priority | — | `priority` (low/normal/high/urgent) |
| Dates | `started_at`, `deadline_at` | `started_at`, `due_at` |
| Original deadline + change history (from → to, reason, when) | ✓ | ✓ |
| Percent complete | recorded, or computed from its tasks when unset | recorded (100 on done) |
| Dependencies | ✓ (list) | ✓ (list) |
| Work completed / outstanding work | via tasks | ✓ / ✓ |
| Challenges | ✓ | ✓ |
| Next action | ✓ | ✓ |
| Last updated | `updated_at` | `updated_at` |

**Status classifications** (the directive's nine): the stored task status
stays `open / in_progress / done / cancelled` for compatibility, and the
register status (`register_status`) stores one of NOT STARTED, PLANNED,
IN PROGRESS, UNDER REVIEW, BLOCKED, AWAITING APPROVAL, ON HOLD. The
**effective classification** JARVIS reports is computed in this order:
`done → COMPLETED`; past deadline → `OVERDUE`; else the stored register
status; else in-progress → IN PROGRESS; else PLANNED (has a date) or
NOT STARTED. Legacy `cancelled` tasks stay honestly labelled CANCELLED and
leave all active counts. Projects classify COMPLETED from their recorded
status, OVERDUE from a passed deadline, else IN PROGRESS/PLANNED.

Write with `ops_task_register` / `ops_project_register`. Changing a deadline
records the original date, the revision and the reason — a task is never
silently discarded; close it, hold it, or record why it moved.

## Daily reports (07:00 / 19:00 WAT)

The server's due-chore sweep calls `ops.run_due_ops()` every cycle:

- **Morning (from 07:00 WAT):** executive summary → previous day's verified
  activities → current projects → today's priorities (ranked: OVERDUE →
  BLOCKED → AWAITING APPROVAL → earliest deadline → priority) → execution
  schedule → pending activities with recorded reasons → opportunities
  identified → potential risks → expected deliverables (explicitly *expected,
  not completed*).
- **Evening (from 19:00 WAT):** executive summary → verified completions →
  progress against the morning plan (each expected deliverable: delivered or
  not, with its current classification; if the morning report was missed the
  evening report says so and assesses against tasks dated today instead) →
  outstanding activities with reasons → new developments → challenges →
  tomorrow's priorities → timeline changes today (from → to + reason) →
  next actions.
- Exactly **once per WAT day** per kind (ledger table `ops_reports`). If
  JARVIS is down at 07:00 but up by 19:00, the morning report is recorded
  **missed** and the evening report carries the day — never back-filled with
  invented content. Yesterday's unsent reports are likewise recorded missed
  on the next run. Reports are delivered as notifications; failures are
  recorded in the chore results (`ops_error`) and retried next cycle.
- `ops_morning_report` / `ops_evening_report` build the same reports on
  demand in chat (delivery stays with the schedule).

## Offline operations + synchronisation

A cached 60-second probe (github.com:443 → 1.1.1.1:443 → 8.8.8.8:53) decides
**ONLINE/OFFLINE** mode; the latest mode is persisted in `ops_state`.
Offline, JARVIS keeps working locally: register writes apply immediately and
every activity is logged in `ops_activity_log` with timestamp, project/task
references, action, status and mode. Queue entries recorded offline carry
their field payload; when connectivity returns, `sync_now` (also automatic
in the chore sweep) reconciles them:

- a payload whose values already match the record was applied locally while
  offline → marked synced, **not applied twice**;
- a payload that would overwrite a record **newer** than the entry is a
  **conflict**: skipped, kept as `conflict`, and reported to Sir — the newer
  record always wins;
- an older payload applies normally. Sync time/status and the pending count
  are recorded and shown on the dashboard; failures stay visible, never
  hidden.

## Proactive monitoring + escalation

Throttled (30 min) inside the chore sweep, `ops.monitor` watches for *changes*
in the overdue set, newly blocked tasks, and tasks due within 48 hours, and
notifies Sir immediately when they change (identical states never re-alert).
Critical deadline risk, major deliverables, significant opportunities,
serious obstacles, approvals needed, security issues and milestones escalate
the same way — concise, factual, action-oriented.

## Dashboard

`GET /api/ops/dashboard` and the `ops_dashboard` tool (also the **Operations
Command** panel on the Executive Dashboard): active/completed projects and
tasks, overdue, blocked, awaiting approval; per-project classification and
percent (labelled recorded vs computed); completed today, in progress, next
scheduled; connectivity mode, last sync, pending sync; business intelligence
(radar opportunities identified, Wealth Engine pipeline under investigation,
grants in preparation, prospects with deadlines within 14 days); and the
current risk list. All aggregated live from recorded rows.

## Tools

| Tool | Approval | Purpose |
|---|---|---|
| `ops_dashboard` | no (L1 read) | The §8 dashboard from records |
| `ops_morning_report` | no (internal) | Build the 07:00 WAT report now |
| `ops_evening_report` | no (internal) | Build the 19:00 WAT report now |
| `ops_task_register` | no (internal record) | Create/update a register task (full field set, deadline history) |
| `ops_project_register` | no (internal record) | Create/update a register project |
| `ops_offline_record` | no (internal record) | Log one offline activity (+ optional payload) |
| `ops_sync_now` | no (internal) | Synchronise the offline queue now |

Governance: `ops_dashboard` is L1; `ops_command` is an L2 cognition domain.
Approvals still gate money, sends, submissions and irreversible actions —
the directive never widens those. Connectivity gains a 22nd surface,
`ops_engine`, reading only stored ops state (it never probes).
