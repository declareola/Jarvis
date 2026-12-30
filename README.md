# JARVIS

JARVIS is the local-first MVP described in `PRD.md`: streaming text chat, persistent SQLite memory, a project register, web search with sources, approved-folder file access, Lagos reminders, an approval gate, and a real action log.

## Local setup (Windows or Linux)

1. Install Python 3.10 to 3.12 and [Ollama](https://ollama.com/).
2. Pull the configured model:

   ```powershell
   ollama pull llama3.1:8b-instruct-q4_K_M
   ```

3. Create a virtual environment and install the local dependencies:

   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   python -m pip install -r requirements-local.txt
   ```

   On Linux/macOS, use `python3 -m venv .venv` and `.venv/bin/activate`.

4. Copy `.env.example` to `.env`. Keep `.env` private; it is excluded from Git. Set a strong `JARVIS_SESSION_TOKEN`, or leave it unset locally to generate a token in `data/session_token` with owner-only permissions.
5. Review `JARVIS_APPROVED_DIRS`. File tools can only read or write inside those folders. Relative paths are resolved from the project directory; `..`, home paths, outside absolute paths, and symlink escapes are refused.
6. Start the server:

   ```powershell
   python run.py
   ```

   The default is `http://127.0.0.1:8000`, bound to localhost. Open that URL in the browser. The UI uses relative API URLs, so the browser never calls another service at localhost.

## Configuration

- `JARVIS_OLLAMA_URL` defaults to `http://127.0.0.1:11434` and is used only by the backend.
- For a hosted OpenAI-compatible model, set `JARVIS_LLM_BASE_URL`, `JARVIS_LLM_MODEL`, and optionally `JARVIS_LLM_API_KEY` in `.env` or the hosting secret store.
- **Free models via [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi)** (recommended free option): it aggregates free tiers from many providers behind one local OpenAI-compatible endpoint with smart routing and failover. Install it with `python scripts/setup_freellmapi.py --write-env` (needs git + Node.js 20.18+; the upstream Docker one-liner and desktop app also work), start it, open `http://127.0.0.1:3001`, add your free provider keys (Groq, Google, OpenRouter, etc.) on its Keys page, and paste the unified key from that page into `JARVIS_LLM_API_KEY`. JARVIS then calls `http://127.0.0.1:3001/v1` with model `auto` (the default when `JARVIS_LLM_MODEL` is unset), including tool calling. Verified locally: `/v1/models` lists `auto` plus tool-capable models, and chat fails plainly until provider keys are added. Privacy note: the router is local, but inference happens at whichever free provider serves the request, so prompts leave the PC; leave `JARVIS_LLM_BASE_URL` unset (Ollama) for fully private local chat.
- Web search uses either a self-hosted `JARVIS_SEARXNG_URL` or `BRAVE_SEARCH_API_KEY`. Without one, search returns a plain configuration error and never invents sources.
- Calendar (read) uses a private ICS feed (`JARVIS_CALENDAR_ICS_URL`), a local `.ics` export (`JARVIS_CALENDAR_ICS_FILE`), or the Google Calendar API (`GOOGLE_ACCESS_TOKEN`). Unconfigured calendar and email are reported plainly in the briefing and in chat; they are never invented.
- Email: Gmail API with `GOOGLE_ACCESS_TOKEN`, or `JARVIS_IMAP_*` for reading and `JARVIS_SMTP_*` for sending. Drafts save locally; sending always goes through the approval gate with the full text shown.
- Voice: the UI uses the browser Web Speech API (push-to-talk, "Hey JARVIS" wake word in Chrome/Edge, read-aloud replies). Server adapters are optional extras: install `requirements-voice.txt` for faster-whisper transcription, and set `JARVIS_PIPER_BINARY` + `JARVIS_PIPER_VOICE` for local Piper speech. Spoken requests land in the same approval gate as typed ones.
- Daily briefing (`JARVIS_BRIEFING_TIME`, default 07:00 Lagos): the Briefing view shows Sir's top-three priorities, due reminders, pending approvals, stale projects, and configured calendar/email. The background loop posts a once-a-day notification when the time passes.
- Specialists: pick JARVIS, Author & Editor, Tech Builder, Prime Time World, Business Builder, Bible Study, or Researcher per chat (or Auto). A specialist changes the working prompt only; every safety gate stays the same.
- Backups: Settings can create a dated SQLite backup and restore one (restore asks you to type `RESTORE BACKUP`).
- **Mission Control departments** (the MCU-blueprint build-out, translated to real local capabilities): a **Mission Control** view and tool set covering tasks with due dates and priorities, missions with auto-planned steps per specialist, an executive plan, weekly review and risk register; **Research Intelligence** (`research_report`) that combines the local document index, memories and projects with web search and full-page reading into cited, saved reports; a **knowledge graph** linking tasks, missions, equipment, projects and research; **Predictive Intelligence** (`forecast_csv` with linear/seasonal-naive/exponential methods and anomaly detection, `simulate_scenario` for growth scenarios — always labelled estimates); **Technical/Security Intelligence** (`system_status`, `network_status`, `security_audit`, `self_diagnostics`, `scan_codebase`, SHA-256 `file_integrity_scan` against approved baselines); **Creative Intelligence** (meeting briefs, action-item extraction, text repurposing, content outlines, engineering calculators and OpenSCAD script generation); **Communication registers** (contacts, with phone numbers kept out of approval previews); an **equipment register** for robots/drones/vehicles with telemetry and maintenance due dates; **Workflows** — named, validated sequences of existing tools Sir can run on demand or on a schedule (`daily 09:30`, `weekly fri 07:00`, `every 2 hours`), where safe workflows run automatically and gated ones queue exactly one approval per slot; **Physical Environment** via Home Assistant (`JARVIS_HOMEASSISTANT_URL` + long-lived token; service calls always need approval); and optional **browser automation** (`browser_snapshot`, `browser_interact`, `browser_screenshot` via Playwright — run `python -m playwright install chromium` first; until then the tools say so plainly). Three new specialist profiles (Operations, Security & Systems, Data & Research) join the existing ones. Fictional capabilities (suit/weapons/robotics control) are never claimed: equipment and home devices are managed only through the registers and configured APIs above.
- **Capability pack** (best-in-class open-source libraries, all local-first and behind the same approval gate): `fetch_webpage`/`read_feed` read public pages and RSS/Atom feeds with an SSRF guard (trafilatura extraction, stdlib fallback); `read_document`/`index_documents`/`search_documents` read and index PDF (pypdf), DOCX/PPTX/XLSX, EPUB and HTML into a searchable FTS5 document index (sensitive files are refused); `describe_image` uses the configured gateway's vision model; `git_status`/`git_log` inspect repositories inside approved folders read-only; `summarise_csv` summarises data files with optional group-by means; reminders can repeat `daily`/`weekly` and reschedule themselves; `consolidate_memories` prunes expired temporary memories and reports duplicates; semantic memory recall (`JARVIS_EMBED_MODEL`) blends vector matches with keyword recall and falls back gracefully without an embedding endpoint; and an **MCP bridge** (`mcp_bridge.py`) connects any local Model Context Protocol server (config in `JARVIS_MCP_SERVERS` or `data/mcp_servers.json`; see `mcp_servers.example.json`) — read-only tools run directly, everything else needs approval first. A server-side openWakeWord check (`/api/voice/wakeword`, `JARVIS_WAKEWORD_MODEL`) fails plainly until its ONNX model files are installed.
- Times are stored as UTC ISO timestamps and displayed in `Africa/Lagos` (WAT).
- Passwords, ID numbers, and card or bank numbers are rejected before memory, reminder, project, search, or approval records are created. Do not put client or manuscript text in web search queries.

## Tests

```bash
python -m pytest -q
```

The automated suite (84 tests) covers restart-safe memory, path traversal and symlink refusal, approval cancellation and execution, backups and restore, real tool-result logging, failed searches, injection-like tool output, UTC/Lagos reminder conversion, reminder firing, token/origin checks, export, and wipe — plus ICS calendar parsing and recurrence, the email draft-to-approved-send flow, file listing and trash deletion, priorities, the daily briefing, specialists, honest voice-adapter failures, and the capability pack (SSRF-guarded web/feed reading, PDF/OOXML document extraction and FTS5 search with sensitive-file refusal, read-only git, CSV summaries, vision descriptions, semantic memory fallback, recurring-reminder rescheduling, memory maintenance, MCP discovery with approval gating for non-read-only tools, and wake-word honesty) — plus Mission Control (task/mission registers and approval gates, executive plan and risks, forecasting and anomaly detection, security audit and self-diagnostics, codebase scanning, file-integrity drift, text intelligence, engineering calculators, cited research reports, knowledge links, workflow scheduling with approval queueing, contacts/equipment registers, Home Assistant with a fake client, browser honesty, and the Mission Control API). Model-specific quality checks from `TESTING.md` still require the configured Ollama model and a search provider; they are not replaced by mocks. Run `python scripts/check_model.py` for the M0 timing check (first words within 5 seconds), and open `/api/health` for a dependency report.

## Vercel

`vercel.json` builds the FastAPI function and the separate static HTML/CSS/JS assets. For a hosted deployment, configure these environment variables in the Vercel project, using encrypted/secret values where appropriate:

- `JARVIS_MODE=cloud`
- `JARVIS_SESSION_TOKEN` (required; never commit it)
- `JARVIS_DATA_DIR=/tmp/jarvis-data`
- `JARVIS_APPROVED_DIRS=/tmp/jarvis-approved`
- `JARVIS_DISABLE_REMINDER_LOOP=1` for serverless deployments
- The hosted model settings and, if wanted, search provider settings

Vercel's `/tmp` filesystem is ephemeral and is not a durable multi-instance database. Use the local SQLite deployment for persistent personal data, or add a durable storage provider before relying on hosted memory across restarts. Reminders only fire while the JARVIS process is running, as required by the MVP; the serverless configuration disables the polling loop. A hosted model endpoint and search provider are also required for chat and web search.

## Scope

Built: streaming chat with specialists, persistent memory, project register with decisions, top-three priorities, daily briefing, web search with sources, approved-folder file browse/read/write/delete (to trash), Lagos reminders, Google/ICS calendar read, email read/draft/send behind approval, browser voice input/output with optional local Whisper/Piper adapters, wake word in Chromium browsers, backup/restore, export and wipe.

Still intentionally out of scope: mouse/keyboard control, arbitrary terminal commands (`run_command` remains not planned), automatic social posting, and multiple user accounts. Smart-home control exists only through a Home Assistant instance Sir configures himself (`call_home_service`, always approval-gated); without that configuration the tools report plainly that it is not set up. Specialist "agents" are prompt profiles under the one orchestrator (ARCHITECTURE.md: no sub-agents in this design). Wake word runs in the browser (Chromium Speech API) with an optional server-side openWakeWord check that reports plainly until its models are installed. The MCP bridge only ever spawns servers Sir configures himself; non-read-only MCP tools always go through the approval gate.
