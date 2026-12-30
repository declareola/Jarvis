# JARVIS To-Do List

Status checked on 30 December 2026. `[x]` means verified in this workspace. `[ ]` means still required. A code implementation is not treated as a live model or provider test.

## Before starting
- [ ] Note PC RAM, GPU and free disk space on Sir's Windows PC. The sandbox has different hardware and is not a substitute.
- [ ] Set the top three priorities and decide whether JARVIS is PAIOS. This needs Sir's decision.
- [x] Create a Git repository with a `.gitignore` for secrets and data.
- [ ] Make the repository private. It is currently public; confirm before changing its visibility.

## M0: Model check
- [ ] Install Python 3.10 to 3.12 and Ollama on Sir's PC. Python 3.11 is verified in the sandbox; Ollama is not installed here.
- [ ] Pull `llama3.1:8b-instruct-q4_K_M`.
- [ ] Time the first word and a full reply on the target PC.
- [ ] Test tool calling with one dummy tool, 20 tries, using the real model.

## M1: Core
- [x] Project skeleton and config file.
- [x] Implement the localhost-only chat server configuration and static UI routes.
- [ ] Serve the chat page on localhost and perform a live browser check.
- [x] SQLite database (see ARCHITECTURE.md).
- [x] Save and search memory, including restart and expiry tests.
- [x] View, edit and delete memories, including API CRUD coverage.
- [x] Project register with status, next action, last update, and separate status freshness.
- [x] Load a shortened system prompt and keep the full charter out of normal chat requests.

## M2: Tools and safety
- [x] Tool router with input validation.
- [x] Implement `search_web` with real source results and honest failure reporting.
- [ ] Configure a search provider and complete a live web-search test.
- [x] `read_file` and `write_file` limited to approved folders, including traversal and symlink refusal tests.
- [x] `set_reminder` with Lagos-time preview and confirmation.
- [x] Reminder edits and deletion use approval previews; relative deadlines stay frozen.
- [x] Verify the reminder loop fires due notifications in an accelerated automated test.
- [x] Verify a reminder fires within one minute in the running application (isolated FastAPI lifespan: 30.0 seconds; target-PC browser check remains separate).
- [x] Approval screen for risky actions, including full content and Cancel-first behavior.
- [x] Action log with real tool results.

## M3: Prove it
- [ ] Run all tests in TESTING.md. The 50 automated tests pass, but model- and provider-dependent checks remain.
- [x] Back up the database and restore it once. Verified against a temporary copy; all 18 tables matched.
- [ ] Use daily for one week and log failures.
- [ ] Fix the top five failures from that daily-use log.

## M4: Voice (only after M3)
- [ ] Push-to-talk recording. Blocked until M3 passes.
- [ ] faster-whisper transcription. Blocked until M3 passes.
- [ ] Piper speech output. Blocked until M3 passes.
- [ ] Spoken actions still need on-screen approval. Not started.

## Backlog
- [ ] Calendar read.
- [ ] Email read and draft.
- [ ] Wake word.
- [ ] Daily briefing.
- [ ] Specialist agents.
