# JARVIS Product Requirements Document

Version 0.1 (draft) | 29 December 2026 | Owner: Olabode Johnson Ilesanmi

## Supporting files

| File | Contents |
|---|---|
| [TODO.md](TODO.md) | Build checklist by milestone |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, stack, data model |
| [TOOLS.md](TOOLS.md) | Tool contracts and permissions |
| [MEMORY.md](MEMORY.md) | What JARVIS remembers and how |
| [SECURITY.md](SECURITY.md) | Threats and controls |
| [TESTING.md](TESTING.md) | Test plan and release gates |
| [SYSTEM_PROMPT.md](SYSTEM_PROMPT.md) | The operating charter |

## 1. Problem

Sir runs many projects (books, software, football media, business, Bible study) with limited time. Context is scattered, work stalls, and a chat assistant forgets and cannot act.

## 2. Goal

A personal assistant on Sir's own computer that remembers, uses tools, and helps him finish work.

## 3. User

One user. No accounts for others in version 1.

## 4. Assumptions (please confirm)

- Windows 10 or 11 PC with at least 16 GB RAM. A GPU is helpful, not required, but CPU replies will be slow.
- Zero or low budget, open-source first.
- Local model (Llama 3.1 8B through Ollama). Web search, email and calendar still need the internet.
- English only in version 1.

## 5. Scope

### In version 1 (MVP)
| ID | Requirement | Done when |
|---|---|---|
| F1 | Text chat with JARVIS persona | A reply streams in the chat window |
| F2 | Persistent memory | A fact told today is recalled after a restart |
| F3 | Project register | Each project shows status, next action, last update |
| F4 | Web search with sources | Answers on current facts include links |
| F5 | Read and write files in approved folders | Access outside those folders is refused |
| F6 | Reminders | A reminder fires at the set Lagos time while JARVIS is running |
| F7 | Approval gate | No write, send or delete happens without a yes |
| F8 | Action log | Every tool call is recorded with its real result |

### Later
- V2: push-to-talk voice, calendar (read), email (read and draft).
- V3: wake word, email sending, specialist agents, daily briefing, phone access.

### Out of scope for version 1
Smart home, controlling mouse and keyboard, running arbitrary terminal commands, automatic posting to social media, multiple users.

## 6. Key user journeys

1. **"What should I work on?"** JARVIS reads the register and priorities, then recommends one next action with a reason.
2. **"Continue the last project."** It retrieves the last state and decisions before doing anything.
3. **"Check this fact."** It searches, cites sources, and says what it could not verify.
4. **"Remind me at 7 pm."** It confirms the date and time, then saves the reminder.

## 7. Non-functional requirements

- First words of a text reply within 5 seconds on the target PC (measure in M0, then adjust).
- Works offline for chat, memory and files.
- All data stored locally and easy to export or delete.
- Failures are reported plainly. Results are never invented.

## 8. Success measures (first 30 days)

- Used on at least 5 days a week.
- At least 3 stalled deliverables completed.
- Zero actions taken without approval.
- At least 9 of 10 memory recall tests pass.

## 9. Milestones

| Milestone | Outcome | Rough effort, part time |
|---|---|---|
| M0 | Model runs and is measured | 1 to 2 days |
| M1 | Chat, memory, project register | 1 week |
| M2 | Tools, approvals, log | 1 to 2 weeks |
| M3 | Testing and daily use | 1 week |
| M4 | Voice (V2 start) | 1 to 2 weeks |

These are estimates, not commitments.

## 10. Risks

| Risk | Response |
|---|---|
| 8B model picks wrong tools or ignores rules | Few tools, checks in code, shorter prompt, try other models |
| PC too slow | Smaller model, shorter context |
| Scope grows before MVP works | Nothing from "Later" until M3 passes |
| Competes with other projects for time | Set it against the top three priorities first |

## 11. Open questions

1. What are the PC's RAM and GPU?
2. Is JARVIS the front end of PAIOS, or a separate project? Recommendation: treat it as the PAIOS MVP so you build once.
3. Gmail and Google Calendar, or Outlook?
4. Will it ever be sold? This affects licence choices (see ARCHITECTURE.md).
