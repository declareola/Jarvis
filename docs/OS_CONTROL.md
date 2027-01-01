# JARVIS OS-Level Control — Install & Pairing Guide

JARVIS can now act on machines and devices — govern­ed, approval-gated, and
honest about what is actually installed. This guide installs every native
piece, per platform, and shows exactly what JARVIS can and cannot do at
each stage. **Nothing here is active until Sir installs and pairs it** —
capability detection reports the truth either way (`os_capabilities`).

## The three control surfaces

| Surface | What | Where it runs |
|---|---|---|
| **Local** | JARVIS on the machine controls that machine (apps, windows, typing, clicking, screenshots, processes) | `oscontrol.py` on the JARVIS machine |
| **Phone** | JARVIS controls an Android phone over ADB (tap/swipe/keys, launch apps, shell, screenshot, info/battery) | `adb` binary on the JARVIS machine ↔ phone |
| **Node** | JARVIS controls *another* device running the agent (a second PC, a laptop, a phone under Termux) | `node_agent.py` on the target device |

Every consequential action (launch, type, click, shell, tap…) is an
**approval-gated L3 tool**: JARVIS shows Sir the preview, Sir approves,
then it executes and is logged. Safe mode / emergency stop refuse them.
Reads (system info, processes, device lists) are L1 and free.

## 1. This machine (local control)

One command, from the repo root, using JARVIS's venv Python:

```bash
python scripts/setup_os_control.py            # dry run — shows the plan
python scripts/setup_os_control.py --install  # installs + verifies
```

That installs `psutil` (processes/system), `PyAutoGUI` + `Pillow`
(mouse/keyboard/screenshots), `pygetwindow` (windows), `pynput`
(unicode typing). Platform notes:

- **Windows**: works out of the box in a desktop session. (GUI control
  needs an interactive desktop — a service/session-0 install cannot see
  or drive the desktop.)
- **macOS**: grant the terminal/Python *Accessibility* permission
  (System Settings → Privacy & Security → Accessibility) or typing/clicking
  will fail — macOS blocks synthetic input without it.
- **Linux**: needs X11 (`DISPLAY` set) — Wayland desktops restrict
  synthetic input by design; use an X11/XWayland session. Headless
  servers need `xvfb` (e.g. `Xvfb :99 & DISPLAY=:99 python run.py`) for
  GUI actions; process/system reads work headless regardless.

Verify: ask JARVIS **"os capabilities"**, or `curl /api/os/capabilities`.
Then try: *"list processes"*, *"screenshot this machine"* (approval),
*"open this URL"* (approval).

## 2. Phone control (Android via ADB) {#phone}

ADB is Google's official debug bridge — no root, no third-party spyware
APK. **The automatic path (recommended)**: `scripts/setup_os_control.py
--install` now also **auto-downloads the official platform-tools** into
`tools/platform-tools/` when `adb` is missing (verified, traversal-safe
extraction; plain failure with manual steps if the network blocks it).
Then `scripts/pair_phone.py` diagnoses the connection, attempts safe
repairs, and walks the pairing (the phone-side *Allow* tap / pairing
code remain Sir's — Android's own locks). In chat: **"phone doctor"**
runs the same diagnosis any time. Manual install, if ever needed:

1. **Install platform-tools** (contains `adb`):
   - Windows/macOS/Linux: <https://developer.android.com/tools/releases/platform-tools>
     — unzip, add the folder to `PATH`, verify with `adb version`.
   - macOS alt: `brew install --cask android-platform-tools`
   - Linux alt: `sudo apt install adb`
2. **On the phone**: Settings → About → tap *Build number* 7× → Developer
   options → **USB debugging** ON (and **Wireless debugging** ON for the
   Wi-Fi path, Android 11+).
3. **Pair**:
   - USB: connect the cable, tap **Allow** on the phone prompt.
   - Wireless: Developer options → Wireless debugging → *Pair device
     with pairing code* (note IP:port + 6-digit code), then:
     `adb pair <ip>:<port> <code>` once, then `adb connect <ip>:<port>`
     (same Wi-Fi, or VPN). The port changes after reboots/re-pairing —
     re-run `adb connect` with the fresh port shown in Wireless debugging.
4. **Verify**: ask JARVIS **"phone status"** → expect `ready: true` with
   your device listed as `device` (not `unauthorized`/`offline`).

Then JARVIS can: phone info/battery, launch apps by package
(`phone_launch_app`, e.g. `com.spotify.music`), tap/swipe coordinates,
keyevents (home/back/enter/volume…), shell commands, screenshots.
Coordinates come from a `phone_screenshot` + vision describe — ask JARVIS
to look, then act.

**Honest limits**: ADB respects the lock screen — JARVIS cannot unlock
the phone or approve biometric prompts (by design). Full "drive any app
like a human" control on arbitrary screens needs an Android
Accessibility-Service companion app; that is a separate build (a signed
APK Sir installs and grants) — say the word and it goes on
`docs/OMEGA_ROADMAP.md`. **iOS cannot be controlled this way** — Apple
forbids ADB-equivalent control; only Sir-configured Shortcuts can act,
and JARVIS will say so plainly.

Viewing/controlling the phone from the PC screen is separate tooling:
[`scrcpy`](https://github.com/Genymobile/scrcpy) (free, USB/Wi-Fi) mirrors
the phone with mouse/keyboard — handy for Sir to watch what JARVIS does.

## 3. Paired node (control another PC/phone) {#node}

For a second machine (office PC, laptop, home server, phone):

1. On the target device (clone/pull this repo, venv active):
   `python node_agent.py` — binds `127.0.0.1:8765`, prints/generates a
   token saved at `data/node_token.txt` (mode 0600).
   Phone-as-node: install **Termux** (F-Droid), `pkg install python`,
   clone the repo, run the same agent — then Termux:API enables
   phone-local extras (battery, notifications) as capabilities appear.
2. On the **JARVIS machine**, pair it — environment:
   `JARVIS_NODE_URL=http://<device-ip>:8765` and `JARVIS_NODE_TOKEN=<token>`
   (or write `data/node_config.json`: `{"url": "...", "token": "..."}` —
   `data/` is gitignored; never commit the token).
   Cross-machine use: bind `--host 0.0.0.0` **only** on a trusted LAN or
   VPN (Tailscale/WireGuard). Never port-forward the agent to the
   internet — the token is full control of that device.
3. Verify: ask JARVIS **"node status"** → reachable + capability report.
   Actions: `node_run` with `system_info`, `list_processes`,
   `window_list`, `launch_app`, `focus_window`, `type_text`,
   `press_keys`, `click`, `screenshot`, `open_url` — all approval-gated
   on the JARVIS side before the node ever hears them.

## Safety model (unchanged doctrine, OS edition)

- **Approval first**: every action tool is L3 — preview shown, Sir
  approves, execution logged (input redacted; secret-like text/commands
  are screened and refused before approval is even proposed).
- **Emergency stop works**: JARVIS's safety plane (`safety_engage`) blocks
  all OS actions instantly; reads/status stay available for monitoring.
- **Autonomy governor**: domain `os_control` sits at level 2
  (external-with-approval). Raising it is itself approval-gated; JARVIS
  will not quietly start acting on its own initiative.
- **Tokens are authority**: node token = full control of that device.
  Keep it in env/`node_config.json` only, rotate by deleting
  `data/node_token.txt` and restarting the agent. ADB authorisation is
  per-machine: revoke a lost PC's key in the phone's Developer options
  (*Revoke USB debugging authorisations*).

## Troubleshooting (plain answers first)

| Symptom | Cause / fix |
|---|---|
| "PyAutoGUI not installed" | Run `scripts/setup_os_control.py --install` with JARVIS's venv python |
| "No graphical display" | Run JARVIS in the desktop session (Windows/macOS) or X11/Xvfb (Linux) |
| Typing/clicks do nothing (macOS) | Python/terminal lacks Accessibility permission (see §1) |
| Phone `unauthorized` | Tap **Allow** on the phone's debugging prompt; check the cable/Wi-Fi |
| Phone disappears after reboot | Wireless-debugging port changed — re-read it in Developer options, `adb connect` again |
| "Node unreachable" | Agent not running, wrong IP/port, firewall, or JARVIS and node on different networks without VPN |
| Action refused by safety plane | Safe mode/emergency stop engaged — `safety_status`, then `safety_release` (approval) |

## Try it (after setup)

- "What can you control right now?" → `os_capabilities` verdicts
- "List this machine's processes / open windows"
- "Take a screenshot and tell me what you see"
- "Phone status" → then "launch Spotify on my phone" (approval)
- "Node status" → "system info on the paired PC" (approval)
