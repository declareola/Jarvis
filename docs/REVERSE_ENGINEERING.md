# Reverse Engineering — RAE (website → API) + REA (evidence on any software)

Two external, MIT-licensed tools JARVIS integrates for the apps that
have **no official API**. JARVIS never vendors them; it uses their
*outputs* (reviewed connector code, cited evidence) under its normal
governance. Readiness any time: *"reverse engineering status"*
(`reverse_engineering_status`) or the connectivity report's
`reverse_engineering` surface. Setup: `scripts/setup_os_control.py
--install` installs RAE and warms REA's cache automatically
(`--no-reverse-eng` skips); dry-run prints the plan.

## The connector ladder

| Situation | Route |
|---|---|
| Official API exists | Built-in connectors (`appsync.py`, `social.py`, `connectivity.py`) |
| No API, but a website | **RAE** capture → typed client → reviewed JARVIS connector |
| No API, only an app/binary/APK | **REA** evidence → understand protocol → connector or informed automation |

## RAE — reverse-api-engineer (kalil0321)

Turns a website into a typed API client: it records the browser
traffic behind the pages, infers endpoints/payloads/auth, generates a
client (Python/TypeScript), and checks it works.

- **Install:** `uv tool install reverse-api-engineer` (or pip) —
  `--install` does this. Manual-capture mode additionally needs
  `pip install 'reverse-api-engineer[manual]'` + `playwright install chromium`.
- **Agent mode:** driven by a coding agent (Claude Code/Codex/Cursor/
  OpenCode) with a browser MCP or the `agent-browser` CLI. JARVIS does
  **not** embed RAE at runtime — Sir (or a coding agent on his PC)
  runs a capture session, then the generated client is reviewed and
  wired into JARVIS as a connector module (reads L1, writes gated,
  stubbed tests) exactly like `social.py`.
- **Manual mode:** Sir drives the browser and logs in himself — the
  mode that fits JARVIS doctrine best. JARVIS never holds Sir's
  password; session material stays in the capture.
- **Secret handling (mandatory):** HAR/recordings contain session
  cookies = credentials. Treat them as 0600 secrets, scrub before any
  commit/log, and use RAE's `purge` when done. RAE hides recognised
  credentials from the model by default — keep it that way.
- **Reality check:** third-party sites may prohibit automated access
  in their terms, and APIs drift. Capture only Sir's own
  accounts/services he's authorised to automate; re-capture when a
  connector breaks. Never use RAE to bypass bot protection, paywalls
  or access controls.

## REA — rea-agents (morluto/rea)

An MCP server + CLI that answers questions about native binaries,
JS/Electron apps, websites, .NET, Android APKs, firmware, SQLite and
recorded runtime/network activity — with **cited evidence** (functions,
IPC channels, network requests) and explicit unknowns.

- **Requirements:** Node.js 22.23.4+ / 24.22.1+ / 26.12.1+ (series
  matters — Node 23/25 don't qualify). REA runs via `npx`; no global
  install. Optional deep providers: Ghidra (free), IDA/Hopper/Binary
  Ninja/Kuna (commercial), JADX for APKs — none required for
  JS/Electron/website/network evidence.
- **In JARVIS:** the `rea` entry ships in `mcp_servers.example.json`
  (scaffolded into `data/mcp_servers.json` create-if-absent). JARVIS's
  bridge exposes it as `mcp__rea__*`: tools advertising `readOnlyHint`
  run freely; anything else is approval-gated with full arguments.
- **Timeout caveat:** the bridge call timeout is 25s; deep REA
  investigations run longer. For those, run the REA CLI
  (`rea … --json`, evidence saved to a file) through JARVIS's gated
  shell tool and have JARVIS read the evidence — same approval path,
  no timeout cliff.
- **What JARVIS does with answers:** understand *how* a Sir-owned app
  or APK behaves (which endpoint, which IPC channel, how a code is
  computed) well enough to build its own clean connector/automation —
  or to verify an unfamiliar downloaded binary before trusting it.
  Evidence is summarised with its limits, never embellished.

## Responsible-use boundaries (both tools)

Aligned with REA's own `DISCLAIMER.md` and JARVIS doctrine:

- Lawful analysis only: Sir's own accounts, software he owns or is
  authorised to examine, interoperability, security research, debugging.
- **Never:** circumvent DRM/licence checks/anti-cheat/bot protection,
  bypass authentication or access controls, copy proprietary code or
  assets, or develop cheats/tampering for online services.
- Understanding ≠ permission to reproduce: JARVIS writes its own
  implementations from evidence; captured recordings and generated
  clients are reviewed (and secret-scrubbed) before any use.
- Every write-path consequence (publishing via a generated connector,
  acting on analysis) still passes JARVIS's approval gates.
