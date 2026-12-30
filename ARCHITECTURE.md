# Architecture

## Flow

```
Browser chat (localhost)
        |
   FastAPI backend  --->  Ollama (Llama 3.1 8B)
        |
  Orchestrator: prompt + memory + tool calls
        |
  Permission check --> Approval (if risky) --> Tool --> Log
        |
     SQLite
```

One orchestrator and no sub-agents in version 1.

## Stack

| Part | Choice |
|---|---|
| Language | Python |
| Backend | FastAPI |
| Frontend | Plain HTML, CSS, JavaScript, kept separate from backend |
| Model server | Ollama, native tool calling |
| Storage | SQLite with FTS5 text search |
| Speech to text (V2) | faster-whisper |
| Text to speech (V2) | Piper |
| Wake word (V3) | openWakeWord |

Check licences before any commercial use. The maintained Piper project is GPL-3.0, voice models have their own terms, and openWakeWord's ready-made models are limited to non-commercial use.

## Data model

| Table | Main fields |
|---|---|
| messages | id, session_id, role, content, created_at |
| memories | id, category, content, source, status, updated_at |
| projects | id, name, objective, status, next_action, updated_at |
| decisions | id, project_id, decision, reason, created_at |
| reminders | id, text, due_at, state |
| tool_log | id, tool, input, result, approved, created_at |
| priorities | id, position (1-3 unique), title, project_id, updated_at |
| email_drafts | id, to_addr, subject, body, status (draft/sent), created_at, updated_at |

Backups are dated SQLite files under `data/backups/` (online backup API);
deleted files move to `data/trash/` instead of being erased.

## Rules

- Safety is enforced in code, not only in the prompt.
- Secrets live in a `.env` file or the Windows Credential Manager, never in the database or prompt.
- Each request sends a short core prompt plus only the relevant memories and project notes. The full charter is too long to send well to an 8B model every time.
- Times are stored in UTC and shown in Africa/Lagos.
