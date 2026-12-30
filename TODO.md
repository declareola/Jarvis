# JARVIS To-Do List

## Before starting
- [ ] Note PC RAM, GPU and free disk space
- [ ] Set the top three priorities and decide whether JARVIS is PAIOS
- [ ] Create a private Git repository with a `.gitignore` for secrets and data

## M0: Model check
- [ ] Install Python 3.10 to 3.12 and Ollama
- [ ] Pull `llama3.1:8b-instruct-q4_K_M`
- [ ] Time the first word and a full reply
- [ ] Test tool calling with one dummy tool, 20 tries

## M1: Core
- [ ] Project skeleton and config file
- [ ] Chat page served on localhost only
- [ ] SQLite database (see ARCHITECTURE.md)
- [ ] Save and search memory
- [ ] View, edit and delete memories
- [ ] Project register
- [ ] Load a shortened system prompt

## M2: Tools and safety
- [ ] Tool router with input validation
- [ ] `search_web`
- [ ] `read_file` and `write_file` limited to approved folders
- [ ] `set_reminder`
- [ ] Approval screen for risky actions
- [ ] Action log

## M3: Prove it
- [ ] Run all tests in TESTING.md
- [ ] Back up the database and restore it once
- [ ] Use daily for one week and log failures
- [ ] Fix the top five failures

## M4: Voice (only after M3)
- [ ] Push-to-talk recording
- [ ] faster-whisper transcription
- [ ] Piper speech output
- [ ] Spoken actions still need on-screen approval

## Backlog
- [ ] Calendar read
- [ ] Email read and draft
- [ ] Wake word
- [ ] Daily briefing
- [ ] Specialist agents
