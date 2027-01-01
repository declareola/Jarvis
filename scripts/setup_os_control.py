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

Nothing is installed and nothing is changed in dry-run mode. OS actions
remain approval-gated inside JARVIS regardless of what is installed here.
"""

from __future__ import annotations

import argparse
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up JARVIS OS-level control on this machine")
    parser.add_argument("--install", action="store_true",
                        help="actually run pip install (default: dry run)")
    parser.add_argument("--dry-run", action="store_true",
                        help="explicit dry run (the default): show the plan only")
    parser.add_argument("--no-adb", action="store_true",
                        help="skip the automatic platform-tools (adb) download")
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
