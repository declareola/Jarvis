"""One-command setup for JARVIS OS-level control on this machine.

    python scripts/setup_os_control.py              # dry run: shows the plan
    python scripts/setup_os_control.py --install    # installs + verifies

What it does:
1. Installs the Python control libraries (psutil, PyAutoGUI, pygetwindow,
   pynput, Pillow) into the *current* interpreter — run it with JARVIS's
   venv python on the target machine.
2. Detects ``adb`` for phone control and prints exact platform-tools
   guidance if it is missing (it never downloads binaries itself).
3. Prints the phone-pairing and node-pairing steps.
4. Verifies: re-imports the capability detector and prints live verdicts.
5. Reverse-engineering readiness (docs/REVERSE_ENGINEERING.md): installs
   RAE (reverse-api-engineer) via uv/pip if missing and warms REA's npx
   cache when Node is new enough — advisory step, failures reported
   plainly and never fail the whole setup. Skip with --no-reverse-eng.

Nothing is installed and nothing is changed in dry-run mode. OS actions
remain approval-gated inside JARVIS regardless of what is installed here.
"""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PACKAGES = ["psutil", "PyAutoGUI", "pygetwindow", "pynput", "Pillow"]

PHONE_STEPS = """\
Phone pairing (Android, via ADB):
  USB:     enable Developer options (tap Build number 7x) -> USB debugging,
           connect USB, tap Allow on the phone. Verify: adb devices
  Wireless (Android 11+): Developer options -> Wireless debugging ->
           Pair device with pairing code (note the IP:port + 6-digit code),
           pair once:  adb pair <ip>:<port> <code>
           then connect: adb connect <ip>:<port>   (same Wi-Fi/VPN)
  iPhone:  Apple does not permit ADB-style control; JARVIS cannot control
           iOS beyond Shortcuts Sir sets up himself. Honest limit.
"""

NODE_STEPS = """\
Node pairing (control THIS machine from JARVIS elsewhere, or vice versa):
  1) On the device to be controlled:   python node_agent.py
     (prints a token; binds localhost by default)
  2) On the JARVIS machine, set env:   JARVIS_NODE_URL=http://<device-ip>:8765
                                       JARVIS_NODE_TOKEN=<token from step 1>
     or write data/node_config.json:  {"url": "...", "token": "..."}
  3) Ask JARVIS: "node status", then "node: system info on the paired PC".
  Phone-as-node alternative: Termux (F-Droid) + python, run the same agent.
"""


def adb_guidance() -> str:
    path = shutil.which("adb")
    if path:
        return f"adb found: {path}"
    plat = sys.platform
    if plat.startswith("win"):
        return ("adb NOT found. Install Android platform-tools: download the "
                "Windows zip from https://developer.android.com/tools/releases/platform-tools\n"
                "unzip, add the folder to your PATH, reopen the terminal, verify: adb version")
    if plat == "darwin":
        return ("adb NOT found. Install with: brew install --cask android-platform-tools\n"
                "(or the platform-tools zip from developer.android.com) — verify: adb version")
    return ("adb NOT found. Install with: sudo apt install adb   (Debian/Ubuntu)\n"
            "or the platform-tools zip from https://developer.android.com/tools/releases/platform-tools\n"
            "verify: adb version")


def pip_command() -> list[str]:
    return [sys.executable, "-m", "pip", "install", *PACKAGES]


# Local config files JARVIS reads from data/ (0600, gitignored). Templates
# carry PASTE_ placeholders which every loader treats as "not configured" —
# scaffolding prepares everything except the secrets only Sir holds.
TEMPLATES: dict[str, dict] = {
    "homeassistant.json": {
        "url": "PASTE_HOMEASSISTANT_URL_HERE", "token": "PASTE_YOUR_LONG_LIVED_TOKEN_HERE",
        "_instructions": "Home Assistant -> Profile -> Long-Lived Access Tokens. See docs/CONNECTIVITY.md."},
    "mqtt.json": {
        "host": "PASTE_BROKER_HOST_HERE", "port": 1883, "username": "", "password": "",
        "client_id": "jarvis",
        "_instructions": "Your MQTT broker (Mosquitto/EMQX/HA MQTT). See docs/CONNECTIVITY.md."},
    "google_client.json": {
        "client_id": "PASTE_YOUR_CLIENT_ID_HERE", "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE",
        "_instructions": "Google console OAuth Desktop client. See docs/APP_INTEGRATIONS.md."},
    "microsoft_client.json": {
        "client_id": "PASTE_YOUR_CLIENT_ID_HERE", "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE",
        "_instructions": "Azure app registration. See docs/APP_INTEGRATIONS.md."},
    "linkedin_client.json": {
        "client_id": "PASTE_YOUR_CLIENT_ID_HERE", "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE",
        "_instructions": "linkedin.com/developers/apps. See docs/SOCIAL.md."},
    "x_client.json": {
        "client_id": "PASTE_YOUR_CLIENT_ID_HERE", "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE",
        "_instructions": "developer.x.com app (OAuth2). See docs/SOCIAL.md."},
    "meta_client.json": {
        "client_id": "PASTE_YOUR_APP_ID_HERE", "client_secret": "PASTE_YOUR_APP_SECRET_HERE",
        "_instructions": "developers.facebook.com app. See docs/SOCIAL.md."},
    "tiktok_client.json": {
        "client_id": "PASTE_YOUR_CLIENT_KEY_HERE", "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE",
        "_instructions": "developers.tiktok.com app. See docs/SOCIAL.md."},
    "n8n.json": {
        "base_url": "PASTE_N8N_BASE_URL_HERE", "webhook_secret": "",
        "_instructions": "Your self-hosted n8n base URL (e.g. http://localhost:5678). See docs/EXTERNAL_STACK.md."},
    "postiz.json": {
        "base_url": "https://api.postiz.com/public/v1", "api_key": "PASTE_POSTIZ_API_KEY_HERE",
        "_instructions": "Postiz API key (Settings -> API) or self-host http://localhost:4007/public/v1. See docs/EXTERNAL_STACK.md."},
    "mixpost.json": {
        "base_url": "PASTE_MIXPOST_BASE_URL_HERE", "api_key": "PASTE_MIXPOST_API_KEY_HERE",
        "_instructions": "Mixpost base URL + API key (Lite API limits; LinkedIn/Instagram need Pro). See docs/EXTERNAL_STACK.md."},
}


def _write_private(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def scaffold_local_configs(data_dir: Path) -> dict[str, list[str]]:
    """Create-if-absent every local config JARVIS needs (templates for
    Sir-issued credentials; REAL generated tokens for inbound hooks).
    Never overwrites an existing file. Returns created/existing names."""
    data_dir.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    existing: list[str] = []
    for name, payload in TEMPLATES.items():
        path = data_dir / name
        if path.exists():
            existing.append(name)
        else:
            _write_private(path, payload)
            created.append(name)
    hooks = data_dir / "hooks.json"
    if hooks.exists():
        existing.append("hooks.json")
    else:
        _write_private(hooks, {
            "doorbell": {"token": secrets.token_urlsafe(24),
                         "description": "Front door button (rename/edit freely)"},
            "motion": {"token": secrets.token_urlsafe(24),
                       "description": "Motion sensor event"},
            "button": {"token": secrets.token_urlsafe(24),
                       "description": "Generic IoT button"},
        })
        created.append("hooks.json (generated tokens — copy them into your devices)")
    example = Path(__file__).resolve().parent.parent / "mcp_servers.example.json"
    mcp = data_dir / "mcp_servers.json"
    if mcp.exists():
        existing.append("mcp_servers.json")
    elif example.exists():
        shutil.copyfile(example, mcp)
        created.append("mcp_servers.json (from example — edit commands)")
    return {"created": created, "existing": existing}


def _data_dir() -> Path:
    try:
        from config import CONFIG

        return Path(CONFIG.data_dir)
    except Exception:  # noqa: BLE001 - fall back to repo-local data/
        return Path(__file__).resolve().parent.parent / "data"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up JARVIS OS-level control on this machine")
    parser.add_argument("--install", action="store_true",
                        help="actually run pip install (default: dry run)")
    parser.add_argument("--dry-run", action="store_true",
                        help="explicit dry run (the default): show the plan only")
    parser.add_argument("--no-adb", action="store_true",
                        help="skip the automatic platform-tools (adb) download")
    parser.add_argument("--no-reverse-eng", action="store_true",
                        help="skip RAE install / REA npx warm-up (docs/REVERSE_ENGINEERING.md)")
    parser.add_argument("--no-external-stack", action="store_true",
                        help="skip external-stack installs: n8n image/npx+uvx warm-ups, "
                             "open-computer-use build (docs/EXTERNAL_STACK.md)")
    args = parser.parse_args(argv)

    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    print("JARVIS OS-control setup")
    print(f"  interpreter: {sys.executable} ({'venv' if in_venv else 'system — prefer JARVIS .venv'})")
    cmd = pip_command()
    print(f"  pip plan: {' '.join(cmd)}")
    print(f"  adb: {adb_guidance().splitlines()[0]}")
    if not args.install:
        import oscontrol

        print(f"  platform-tools plan: download {oscontrol._platform_tools_url()} "
              f"-> tools/platform-tools/ (official Google zip, auto-extracted)")
        scaffold_names = [f"data/{name}" for name in TEMPLATES] + \
            ["data/hooks.json (generated tokens)", "data/mcp_servers.json (from example)"]
        print(f"  config scaffold plan (create-if-absent): {', '.join(scaffold_names)}")
        print("  reverse-engineering plan (docs/REVERSE_ENGINEERING.md):")
        try:
            import reverseeng

            for item in reverseeng.install_plan():
                print(f"    - {item['component']}: {'present' if item['present'] else item['action']}")
        except Exception as exc:  # noqa: BLE001 - doctor must never crash the dry run
            print(f"    - unavailable ({exc.__class__.__name__})")
        print("  external-stack plan (docs/EXTERNAL_STACK.md):")
        try:
            import extstack

            for item in extstack.install_plan():
                print(f"    - {item['component']}: {'present' if item['present'] else item['action']}")
        except Exception as exc:  # noqa: BLE001 - advisory section must never crash
            print(f"    - unavailable ({exc.__class__.__name__})")
        print("\nDry run — nothing installed or downloaded. Re-run with --install to execute.")
        print("\n" + adb_guidance())
        print("\n" + PHONE_STEPS)
        print(NODE_STEPS)
        return 0

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    tail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-500:]
    print(tail)
    if proc.returncode != 0:
        print("pip install FAILED (see output above). Fix the error, then re-run --install.")
        return 1

    import oscontrol

    adb_ok = True
    if args.no_adb:
        print("\nSkipping platform-tools download (--no-adb).")
    else:
        print("\nEnsuring Android platform-tools (adb) — automatic download if missing...")
        try:
            ensured = oscontrol.ensure_platform_tools(download=True)
            print(f"  adb ready: {ensured['adb_path']} ({ensured['source']})")
        except oscontrol.OSControlError as exc:
            adb_ok = False
            print(f"  adb automatic install FAILED: {exc}")

    print("\nScaffolding local config files (create-if-absent; templates carry PASTE_ "
          "placeholders JARVIS treats as 'not configured' until Sir pastes real values)...")
    try:
        scaffolded = scaffold_local_configs(_data_dir())
        for name in scaffolded["created"]:
            print(f"  created data/{name}")
        for name in scaffolded["existing"]:
            print(f"  kept existing data/{name}")
        if scaffolded["created"]:
            print("  Next: paste real credentials into the PASTE_ templates (each file's "
                  "_instructions names its guide), then run the connect scripts.")
    except OSError as exc:
        print(f"  Config scaffolding FAILED ({exc.__class__.__name__}) — create data/ files manually per docs.")

    if args.no_reverse_eng:
        print("\nSkipping reverse-engineering tooling (--no-reverse-eng).")
    else:
        print("\nEnsuring reverse-engineering tooling (RAE + REA; docs/REVERSE_ENGINEERING.md)...")
        try:
            import reverseeng

            rev = reverseeng.ensure_reverseeng()
            for line in rev["actions"]:
                print(f"  {line}")
            for line in rev["failures"]:
                print(f"  FAILED (advisory): {line}")
        except Exception as exc:  # noqa: BLE001 - advisory step must not fail setup
            print(f"  FAILED (advisory): reverse-engineering check unavailable ({exc.__class__.__name__})")

    if args.no_external_stack:
        print("\nSkipping external-stack installs (--no-external-stack).")
    else:
        print("\nEnsuring external stack (n8n/Postiz/Mixpost sidecars guided; MCP warm-ups; "
              "open-computer-use build when toolchain present)...")
        try:
            import extstack

            ext = extstack.ensure_extstack()
            for line in ext["actions"]:
                print(f"  {line}")
            for line in ext["failures"]:
                print(f"  FAILED (advisory): {line}")
        except Exception as exc:  # noqa: BLE001 - advisory step must not fail setup
            print(f"  FAILED (advisory): external-stack check unavailable ({exc.__class__.__name__})")

    caps = oscontrol.capabilities()
    print("\nLive capability verdicts after install:")
    for verdict in caps["verdicts"]:
        print(f"  - {verdict}")
    print("\n" + adb_guidance())
    print("\n" + PHONE_STEPS)
    print(NODE_STEPS)
    if adb_ok:
        print("Done. Restart JARVIS, then ask: 'os capabilities' and 'phone doctor'. "
              "Every OS action still needs Sir's approval.")
        return 0
    print("Setup PARTIAL: Python libraries installed, but adb is still missing (see above) — "
          "fix that step, then re-run --install (it is idempotent).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
