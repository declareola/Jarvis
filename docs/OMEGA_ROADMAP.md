# JARVIS OMEGA — implementation roadmap and capability states

Sir's OMEGA Master Architecture (`docs/JARVIS_OMEGA_Master_Architecture.pdf`,
31 Dec 2026) is the governing blueprint. This record maps its stages and
operating principles to what is actually built, integrated, connected,
tested or still proposed — per §40, installation is not completion and an
intended capability is never reported as an implemented one. The live
register (`capability_register` tool / `GET /api/omega/capabilities`) is
the operational source; this table is the dated snapshot at build time.

## Stage status

| Stage (§39) | State | Evidence in JARVIS |
|---|---|---|
| 1 — Foundation: orchestrator, identity, permissions, memory, agent framework, tool execution, audit, security | **Verified operational** | Orchestrator + 17 specialist profiles, approval gates, session token/origin/lockout, tool-result logging, FTS5 + semantic memory, encrypted storage |
| 2 — Personal digital control: computer, mobile, browser, files, voice, continuity | **Operational with limitations** | sysmon/browserops/workflows/files on the PC; voice adapters + PWA. Sir-side: model/search keys, Playwright Chromium, phone PWA install |
| 3 — Physical environment: Home Assistant, appliances, sensors, energy | **Integrated, not connected** | `home.py` client with honest plain failures; Sir's HA URL/token not yet set |
| 4 — Advanced intelligence: research, business, finance, scientific computing, engineering, prediction | **Integrated** | Research reports with citations, partner divisions (business/finance/opportunity), science scaffolding (hypotheses, feasibility, reproducibility, evidence maps), engineering calculators + CAD-script generation, analytics forecasting. No FEA/CFD solver embedded |
| 5 — Perception & spatial: vision, multimodal, spatial mapping, digital twin, AR/VR | **Partially integrated; AR/VR proposed** | Vision descriptions, document extraction, process digital twin, device registers. Cameras/live streams and AR/VR are hardware-dependent and **proposed**, not built |
| 6 — Robotics & autonomy: ROS 2, telemetry, missions, fleet, safe execution | **Proposed (software core built)** | `robotics.py`: register, telemetry, mission state machine, safe-stop/return-to-base, fleet faults — all real. No ROS 2, SDK or device connected; `connection="none"` robots can never start a mission |
| 7 — OMEGA integration: coordination, cross-division workflows, proactive assistance, controlled improvement, resilience | **Integrated (this build)** | Governance (§36–40), safety control plane (§27), proactive alerts, evolution capability map (29 divisions), controlled-improvement register |

## What this build added (31 Dec 2026)

- **Command classification (§36)** — every tool at Level 1 Routine,
  2 Reversible, 3 Consequential or 4 Critical (`classify_command`,
  `command_classification`); unknown/MCP names default to consequential.
- **Safety control plane (§27)** — `safety.py`: normal / safe_mode /
  emergency_stop modes gating *every* `execute_tool` call (MCP included)
  by command level; engaging is immediate and approval-free, releasing
  requires Sir's approval, engaging the stop halts all active robot
  missions; manufacturer interlock register with physical-test records;
  fail-safe procedures and a derived safe-shutdown checklist.
- **Capability register (§40)** — honest OMEGA states per capability with
  limitations; unconfigured search reports `temporarily_unavailable`,
  robotics hardware and AR/VR report `proposed`.
- **Execution transparency (§37)** — summaries from the live tool log:
  recorded outcomes including failures; submission is never success.
- **Conflict register (§38)** — agent disagreements with positions,
  documented resolution criteria, escalation for consequential disputes;
  proactive alerting surfaces escalated conflicts and safety states.
- **Controlled self-improvement (§§21–22)** — limitation → proposal →
  approval-reference-gated status (approved/deployed require the
  reference); nothing self-deploys.
- **Autonomous systems core (§16)** — robot register with honest
  connection states, telemetry with battery/staleness faults, mission
  state machine (planned/active/paused/completed/aborted), safe-stop on
  abort and on emergency stop, shared-boundary zone-conflict detection.
- Three new divisions in the evolution map (29 total) and three
  specialists (governance, safety, robotics); briefing `partner.omega`
  surfaces safety mode, escalated conflicts and fleet state.

## Deliberately not claimed

PostgreSQL/vector stores, MQTT/Matter/Zigbee/Z-Wave, ROS 2, drone/robot
SDKs, live camera/audio perception streams and AR/VR remain **candidate
technologies (§33)** — the local-first SQLite vault (see
`docs/STORAGE.md`) stays the deployment until Sir directs otherwise.
Physical interlock tests, device pairing and any hardware operation are
Sir-side provisioning, recorded here only as registers and procedures.

## Sir-side items this stage leaves open

Model provider keys, web-search provider, Home Assistant URL/token,
Playwright Chromium, openWakeWord models, backup passphrase, phone PWA,
and any robot/drone hardware with its SDK — each turns a labelled state
in the capability register from *proposed/integrated* to *connected*
only when it actually works end-to-end and is re-tested.
