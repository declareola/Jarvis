# JARVIS To-Do List

Everything below is built in code. The only items left for Sir are the
physical/human steps: run `scripts/check_model.py` on the target PC (M0
timing), set the top three priorities in the Briefing view, optionally
configure calendar/email credentials, and the one-week daily-use trial (M3).

## Before starting
- [x] Create a private Git repository with a `.gitignore` for secrets and data
- [ ] Note PC RAM, GPU and free disk space *(Sir's machine)*
- [ ] Set the top three priorities in the Briefing view; JARVIS is the PAIOS front end

## M0: Model check
- [x] `scripts/check_model.py` times the first word and a full reply
- [x] `/api/health` reports provider, model endpoint reachability and every integration
- [ ] Install Python 3.10 to 3.12 and Ollama; pull `llama3.1:8b-instruct-q4_K_M` *(Sir's PC)*
- [ ] Run the timing check and the 20-try tool-calling test on the target PC *(Sir's PC)*

## M1: Core
- [x] Project skeleton and config file
- [x] Chat page served on localhost only (cloud mode needs a set session token)
- [x] SQLite database (see ARCHITECTURE.md), FTS5 search
- [x] Save and search memory; view, edit and delete memories
- [x] Project register with decisions and staleness flags
- [x] Short core prompt per request, optional full charter toggle
- [x] Top-three priority register (Briefing view)

## M2: Tools and safety
- [x] Tool router with input validation, timeouts and real-result logging
- [x] `search_web` (SearXNG or Brave), `read_file`/`write_file`/`list_files`/`delete_file` in approved folders
- [x] `set_reminder` with Lagos confirmation preview
- [x] Approval screen for risky actions (full content, Cancel default)
- [x] Action log view

## M3: Prove it
- [x] Automated suite: 64 tests (`python -m pytest -q`), incl. restore round-trip and the capability pack
- [x] Back up the database and restore it (Settings → Backup & restore)
- [ ] Use daily for one week and log failures *(Sir)*
- [ ] Fix the top five failures from that week *(after the trial)*

## M4: Voice
- [x] Push-to-talk recording (browser Speech API; server faster-whisper fallback)
- [x] Transcription: browser by default, optional faster-whisper (`requirements-voice.txt`)
- [x] Speech output: browser read-aloud, optional local Piper (`JARVIS_PIPER_*`)
- [x] Spoken actions still need on-screen approval

## V2/V3 built alongside
- [x] Calendar read (ICS file/feed or Google Calendar API)
- [x] Email read and draft (Gmail API or IMAP); email sending behind approval (V3)
- [x] Wake word ("Hey JARVIS") in Chromium browsers; server openWakeWord remains an optional future adapter
- [x] Daily briefing (view, `daily_briefing` tool, 07:00 Lagos notification)
- [x] Specialist agents as prompt profiles under the one orchestrator
- [ ] Phone access / PWA install *(future; the UI is responsive today)*

## Capability pack (built)
- [x] Web reading (`fetch_webpage`, trafilatura + stdlib fallback, SSRF guard) and feeds (`read_feed`, feedparser)
- [x] Documents: PDF/OOXML/EPUB/HTML extraction (pypdf + stdlib), FTS5 chunk index, sensitive-file refusal; `read_document`, `index_documents`, `search_documents`
- [x] Vision descriptions (`describe_image`), read-only git status/log, CSV summaries with group-by means
- [x] Semantic memory recall via embeddings with FTS5 fallback (`JARVIS_EMBED_MODEL`)
- [x] Recurring reminders (daily/weekly, self-rescheduling) and memory maintenance (`consolidate_memories`, daily prune)
- [x] MCP bridge: stdio servers from `JARVIS_MCP_SERVERS`/`data/mcp_servers.json`, on-demand discovery, approval for non-read-only tools
- [x] Server-side openWakeWord check that fails plainly until its ONNX model files are installed
- [ ] Install openWakeWord ONNX models on the target PC *(Sir's machine; endpoint reports status honestly until then)*
- [ ] Deferred heavyweight options, only if needed: Docling, Crawl4AI, browser automation (Playwright/browser-use), mem0, sqlite-vec
