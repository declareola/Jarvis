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
- Web search uses either a self-hosted `JARVIS_SEARXNG_URL` or `BRAVE_SEARCH_API_KEY`. Without one, search returns a plain configuration error and never invents sources.
- Times are stored as UTC ISO timestamps and displayed in `Africa/Lagos` (WAT).
- Passwords, ID numbers, and card or bank numbers are rejected before memory, reminder, project, search, or approval records are created. Do not put client or manuscript text in web search queries.

## Tests

```bash
python -m pytest -q
```

The 52-test automated suite covers restart-safe memory, path traversal and symlink refusal, approval cancellation and execution, reminder edit/delete approvals, frozen relative deadlines, backups, real tool-result logging, failed searches, injection-like tool output, UTC/Lagos reminder conversion, reminder firing, token/origin/bootstrap checks, export, and wipe. Model-specific quality checks from `TESTING.md` still require the configured Ollama model and a search provider; they are not replaced by mocks.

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

Voice, calendar, email, wake word, smart-home control, arbitrary terminal commands, and specialist sub-agents are intentionally not included in this MVP.
