# Persistence, Safe Memory & Interface Layout

Sir's requirement: nothing JARVIS does is ever lost — not to logout,
refresh, restart, or time spent offline — memory stays safe, the
interface never overwhelms, and JARVIS can rearrange its own UI at
Sir's request. Ask anytime: *"persistence status"*, *"back up now"*,
*"hide the Files tab"*, *"focus mode"*.

## Nothing is lost (durability layers)

1. **One database, crash-durable writes.** Everything — chat history,
   memories, projects, pipelines, approvals, Sentinel's hash-chained
   log, Wealth Engine records — lives in SQLite on Sir's machine with
   `journal_mode=WAL` and `PRAGMA synchronous=FULL`: a committed write
   survives app crashes, OS crashes and power loss, not just refresh.
2. **Automatic verified backups.** The scheduled chores call
   `maybe_daily_backup()`: fresh daily (when the newest copy is >20h
   old) → consistent online backup (`db.backup_db`) → integrity-verified
   → pruned to the newest 14 in `data/backups/`. `backup_now` does it
   on demand. Restores exist in Settings (Backup & restore) and refuse
   corrupt files.
3. **Resume after offline/restart.** At startup `resume_sweep()` runs:
   database integrity check, fires every reminder that came due while
   JARVIS was away (atomically, once), counts approvals still awaiting
   Sir, and leaves a visible "resume" notification + `resume_state.json`.
   Scheduled workflows keep flowing through the due-chores path;
   nothing silently drops. Chat composed offline queues in the browser
   (PWA offline queue) and sends when back online; server-side history
   is the durable copy either way.
4. **Safe memory, visibly.** `persistence_status` reports integrity,
   journal mode, backup count/age, and row counts (memories, messages,
   projects, Sentinel events…) — loss would show up here, never hide.
   Sentinel's tamper-evident log rides in the same DB/backups.

**Honest limit:** local backups protect against bad states/deletes,
not a dead disk. Copy `data/backups/` (or a Settings export) to a
second place — JARVIS says this in every backup result rather than
pretending local copies are magic.

## Interface Sir can rearrange

The dashboard has 13 tabs; Sir need not face all of them. The layout
(tab order, hidden tabs, focus mode) is stored **server-side** in
`data/ui_layout.json`, so it survives refresh, logout and device
switches, and open dashboards pick changes up live (~30s poll).

- **By voice/chat:** *"hide the Files and Log tabs, put Wealth first"*,
  *"focus mode"*, *"minimal tabs"*, *"restore the full layout"* →
  `ui_layout_set` / `ui_layout_reset`.
- **By buttons:** Settings → Interface layout presets (Default / Focus
  / Minimal). Focus mode collapses tab labels to icons.
- **Safety rails:** unknown tab names rejected; **Chat and Settings can
  never be hidden** (Sir can always reach chat and undo), at least two
  tabs stay visible; if the active tab is hidden, the UI moves to a
  visible one. Reset restores the factory order instantly.

Views: omega (Executive Dashboard), chat, briefing, mission (Mission
Control), wealth, memory, projects, reminders, email, files,
approvals, log, settings.
