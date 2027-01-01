# JARVIS go-live — 1 January 2027 production checklist

Sir: **what is ready, what is left, and exactly how to finish each item.**
Companion docs: `docs/STORAGE.md` (backups/secrets), `docs/OMEGA_ROADMAP.md`,
`docs/PROMPT_LIBRARY_WEALTH_ROADMAP.md`, `TODO.md`.

## Decisions confirmed by Sir (baked in)

| Decision | Value | Where it lives |
|---|---|---|
| Billionaire definition | **USD 1,000,000,000** supportable personal net worth by 31 Dec 2027 | Wealth target register (`set_wealth_target`, approval-gated). USD is marked CONFIRMED; NGN shows "not chosen". |
| ITECH GROUPS NIGERIA | Sir's **new business, pre-revenue**; every naira/kobo in and out is recorded in the business measurement ledger so "how much has been made" is always provable | `business_transactions` register + `business_performance` tool; starts at an honest zero until transactions are recorded |

## Production-ready now (verified)

- **300 tools**, 29 specialists, full safety plane (L1–L4 classification;
  safe/emergency-stop modes gate *all* execution incl. direct HTTP writes;
  engage is instant, release needs Sir's approval on screen).
- Approval gate on every consequential action (send/submit/delete/pay-class).
  Nothing moves money, submits applications, sends mail or books anything
  without Sir's on-screen approval. Drafting ≠ sending, by design.
- Registers: tasks/missions/projects, finance (invoices, budgets, debts),
  JSII investigations/evidence, opportunities + wealth positions/target,
  commercialisation assessments, business transactions, household, meetings,
  jobs, robotics (honest states), governance/safety registers.
- Encrypted backups (AES-256-GCM); secrets live only in `.env` /
  `data/session_token` / passphrase file (0600), never in the database or Git.
- Test suite: **368 tests** (`python -m pytest -q`) — see last run in README.
- OS-level control (optional but recommended before go-live): `python scripts/setup_os_control.py --install` on the JARVIS PC (auto-downloads Android platform-tools/adb too), pair Sir's phone with `scripts/pair_phone.py` (only the phone-side Allow tap is manual), optionally run `node_agent.py` on other devices — full steps and safety model in `docs/OS_CONTROL.md`. Verify any time with "os capabilities" / "phone doctor" in chat or Mission Control → Devices & OS Control. Connected apps: one-time Google/Microsoft OAuth setup per `docs/APP_INTEGRATIONS.md`, then token refresh is automatic. Home/IoT: Home Assistant token, MQTT broker, webhook hooks and MCP servers per `docs/CONNECTIVITY.md` — verify all surfaces any time with "connectivity report". Social (LinkedIn/X/Meta/YouTube/TikTok CRUD): developer apps + connect scripts per `docs/SOCIAL.md`. Note: `--install` scaffolds every `data/*_client.json` template + generated hook tokens automatically — Sir only pastes real credentials.
- Voice activation: tap **Wake: Off → Wake: On** (dashboard voice bar or Chat), then say **"Hey JARVIS"** — JARVIS greets you ("At your service, Sir"), listens for the command, executes it in chat, and resumes listening. The mic button is push-to-talk. Works in Chrome/Edge with microphone permission; preference persists across reloads. For the server wake word, ask JARVIS to run `download_wake_models` once (approval-gated). Compare capabilities honestly in `docs/JARVIS_VS_STARK_ANALYSIS.md`.
- Default landing view is the animated OMEGA Executive Dashboard (live-fed from the registers; classic Chat/Briefing/Mission Control/Wealth views unchanged beneath it).
- Live smoke verified: wealth endpoints, approval-gated target, safety stop
  refusing new tools, frontend Wealth 2027 view.

## Step-by-step: get JARVIS running on Sir's PC (do this first)

```powershell
# Windows (PowerShell). Linux/macOS: python3 -m venv .venv && .venv/bin/activate
git clone https://github.com/declareola/Jarvis.git
cd Jarvis
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements-local.txt
```

1. **Create `.env`** in the repo root (see table below). Keep it private.
2. **Session token:** either set `JARVIS_SESSION_TOKEN` in `.env` (long random
   string), or leave unset — JARVIS generates one into `data/session_token`
   (0600) on first start. Copy it into the web UI gate when prompted.
3. **Approved folders:** set `JARVIS_APPROVED_DIRS` (e.g. `./approved` plus
   your documents folder). File tools can only touch these.
4. **Start:** `python run.py` → open `http://127.0.0.1:8000`.
5. **Verify:** `GET /api/health` shows database OK; open the UI and confirm
   the Wealth 2027 view loads.

### `.env` — what each setting does and how to get it

**Required for a sane go-live**

| Variable | What it is | How to obtain |
|---|---|---|
| `JARVIS_SESSION_TOKEN` | Login token for the UI/API | Generate: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `JARVIS_CRON_SECRET` | Secret for scheduled ticks (briefing/news) | Same generator, different value |
| `JARVIS_APPROVED_DIRS` | Folders JARVIS may read/write files in | Your own paths, `;`-separated on Windows |

**AI model (pick one — chat needs a model)**

| Option | Variables | How |
|---|---|---|
| Ollama (fully local, private) | `JARVIS_OLLAMA_URL` (default `http://127.0.0.1:11434`), `JARVIS_MODEL` (default `llama3.1:8b-instruct-q4_K_M`) | Install Ollama, `ollama pull llama3.1:8b-instruct-q4_K_M` |
| FreeLLMAPI (free cloud tiers) | `JARVIS_LLM_BASE_URL=http://127.0.0.1:3001/v1`, `JARVIS_LLM_API_KEY=…`, `JARVIS_LLM_MODEL=auto` | `python scripts/setup_freellmapi.py --write-env` — note: prompts leave the PC to whichever free provider answers |

**Optional — enable when you want that capability live**

| Capability | Variables | How to obtain / enable |
|---|---|---|
| Web search (radar scans, research) | `JARVIS_SEARXNG_URL` **or** `BRAVE_SEARCH_API_KEY` | Run a SearXNG instance, or get a free Brave API key. Without it, search tools fail plainly and say so. |
| Email reading + sending | `GOOGLE_ACCESS_TOKEN` (Gmail API) or `JARVIS_IMAP_HOST/PORT/USER/PASSWORD` (+ `JARVIS_SMTP_*` for sending) | Google OAuth token, or your mail provider's IMAP/App-Password settings |
| Google Calendar | `GOOGLE_ACCESS_TOKEN` + `JARVIS_GOOGLE_CALENDAR_ID=primary`, or `JARVIS_CALENDAR_ICS_URL` | ICS: Google Calendar → Settings → "Secret address in iCal format" |
| Home Assistant | `JARVIS_HOMEASSISTANT_URL`, `JARVIS_HOMEASSISTANT_TOKEN` | HA → Profile → Long-lived access tokens. Service calls always need approval. |
| Browser automation | — (code present) | `.venv\Scripts\python -m playwright install chromium` then tools work; until then they say so plainly |
| Wake word ("Hey Jarvis") | `JARVIS_WAKEWORD_MODEL` | Download the openWakeWord ONNX models into the expected folder; browser push-to-talk works regardless |
| Spoken replies (server voice) | `JARVIS_PIPER_BINARY` (+ voice model) | Install Piper TTS; browser read-aloud works without it |
| Breaking news | `JARVIS_NEWS_ENABLED=1` (default), `JARVIS_NEWS_FEEDS` | Comma-separated RSS/Atom URLs |
| Phone access (PWA on phone) | `JARVIS_MODE=local` stays loopback-only for safety; for phone use, expose via your own trusted tunnel/VPN, or deploy the viewer to Vercel with `JARVIS_SESSION_TOKEN` + `JARVIS_CRON_SECRET` set there | Vercel dashboard → Settings → Environment Variables |
| MCP servers | `JARVIS_MCP_SERVERS` | JSON config; read-only by default, writes approval-gated |

**Security hardening (5 minutes, do at go-live)**
- Linux/macOS: `chmod 600 .env data/session_token data/backup_passphrase`
- Windows: keep the repo in your user folder only; do not sync `.env` to cloud drives.
- Full-disk encryption on (BitLocker/Device Encryption) — the PC is the vault.
- Set a backup passphrase: create `data/backup_passphrase` (≥12 chars) **or**
  `JARVIS_BACKUP_PASSPHRASE` in `.env`. Never tell JARVIS/chats the passphrase;
  it is never accepted as a tool argument. Full procedure: `docs/STORAGE.md`.
- First encrypted backup: Settings → Backup & restore → Create encrypted
  backup. Keep the `.db.enc` off-machine. Do one restore drill in week 1.

## First-day seeding (say these to JARVIS in chat, after first start)

1. "Set my billionaire target: USD 1 billion by 31 December 2027, confirmed."
   (Approval screen will appear — approve it. Until then it stays unconfirmed.)
2. "Seed the billionaire charter data." → 9 commercialisation assessments
   (incl. ITECH GROUPS NIGERIA) + service portfolio.
3. "Register the library agents and seed the technology candidates."
4. Record your starting wealth: "Add wealth position: [asset/liability],
   [amount] [NGN/USD], verified, source: [bank statement etc.]" — repeat per
   account. Only mark *verified* with a source; otherwise it records as an
   estimate. Net worth and the USD gap then compute honestly.
5. **ITECH measurement starts now:** record every flow as it happens, e.g.
   "Record ITECH transaction: income 250000 NGN from Client X for web design,
   2027-01-03" / "…expense 15000 NGN for domain, 2027-01-04". Ask anytime:
   "How much has ITECH made?" → per-currency income/expenses/net + monthly.
6. "Run a wealth radar scan" (needs search configured) and "Show my daily
   wealth briefing" to see the command centre live.

## Daily / weekly rhythm (built in)

- Morning briefing (UI **Briefing** view; scheduled via
  `JARVIS_BRIEFING_TIME=07:00` when the cron tick runs) now includes top
  wealth opportunity + deadlines.
- Radar: ask for a scan, or schedule a workflow ("daily 08:00 run
  wealth_radar_scan grants") — scans stage scored opportunities for your
  review; JARVIS never applies or submits.
- Weekly: "Show my wealth command centre" + "Weekly wealth review" —
  opportunities funnel, ITECH net movement, deadlines, decisions for Sir.

## What is deliberately NOT automatic (needs Sir, by both charters' rules)

- Sending email/messages, submitting grants/proposals, publishing content,
  booking/paying anything: drafted and presented, sent only after approval.
- Legal/tax sign-off: documents are summarised; qualified professionals decide.
- Robot hardware control: registers/plans/safety logic are real; no device is
  connected until Sir provisions hardware + SDK (ROS 2/vendor) and records
  physical interlock tests (see `docs/OMEGA_ROADMAP.md`).
- Background monitoring claims: JARVIS only claims monitoring while a
  scheduled workflow/tick is actually running.

## Remaining optional work (in priority order)

1. ✅ Billionaire definition — **USD 1bn confirmed** (done above).
2. ✅ ITECH measurement ledger — done; habit: record flows same-day.
3. Seed verified starting net worth (Step 4 above) — *Sir, 30 minutes*.
4. Search provider → radar + research go live — *Sir, ~10 minutes*.
5. Email/calendar config → triage + briefing sections go live — *Sir*.
6. First encrypted backup + restore drill — *Sir, week 1*.
7. Choose first 1–2 productised services + pricing (from the 4 demonstrated)
   and approach first customers with approved proposals.
8. Home Assistant token, Playwright Chromium, wake-word models, Piper —
   enable opportunistically; JARVIS says plainly until each is installed.
9. Physical interlock tests + robot hardware — only when hardware exists.
10. `.env` 0600 / disk encryption check — go-live day (above).

## If something breaks

- **Rollback code:** `git checkout <previous commit>` (see `git log`) and restart.
- **Rollback data:** Settings → Backup & restore → Restore encrypted backup
  (integrity-checked before swap; wrong passphrase changes nothing).
- **Login loops:** confirm `JARVIS_SESSION_TOKEN` matches the UI gate value,
  or read `data/session_token`.
- **Tool "not configured" errors:** that capability's provider is unset —
  see the `.env` table; nothing is faked.
- **Safety stop engaged:** release requires your on-screen approval
  (Approvals view) — by design, never automatic.

## Verify before calling it live

```powershell
python -m pytest -q            # full suite green
# then in the running UI: Briefing loads, Wealth 2027 shows USD target +
# ITECH measured card (zero baseline until first transaction), and
# /api/health reports database OK.
```
