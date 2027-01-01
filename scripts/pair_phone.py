"""Phone pairing assistant: diagnose, wait for Sir's Allow tap, pair
wireless devices — everything scriptable, automated.

    python scripts/pair_phone.py                  # diagnose + wait for the phone
    python scripts/pair_phone.py --check          # one-pass diagnosis, no waiting
    python scripts/pair_phone.py --pair "192.168.1.20:37145 483920"
                                                  # wireless pairing code (shown on phone)
    python scripts/pair_phone.py --connect 192.168.1.20:37145

The two things NO script can do (Android's own locks — by design):
1. Enable Developer options / USB debugging the very first time
   (Settings -> About -> tap Build number 7x).
2. Tap "Allow" on the phone's debugging prompt / read the 6-digit
   wireless pairing code off the phone screen.

Everything else this script automates: finding or auto-downloading adb
(via the setup), device-state diagnosis, polling until the Allow tap
lands, `adb pair` + `adb connect` for wireless, offline-device revival,
and a final end-to-end probe (model + battery read from the phone).

Exit codes: 0 = phone connected & responding, 1 = not yet (the printed
next action says exactly what remains).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import oscontrol  # noqa: E402


def _devices() -> list[dict]:
    try:
        return oscontrol.adb_devices()
    except oscontrol.OSControlError:
        return []


def _ready(devices: list[dict]) -> dict | None:
    return next((d for d in devices if d["state"] == "device"), None)


def _probe(serial: str) -> str:
    try:
        model = oscontrol._adb_shell(serial, "getprop", "ro.product.model").strip()  # noqa: SLF001
        return model or "responded"
    except oscontrol.OSControlError as exc:
        return f"probe failed: {str(exc)[:160]}"


def report(devices: list[dict]) -> int:
    ready = _ready(devices)
    if ready:
        print(f"CONNECTED: {ready['serial']} ({_probe(ready['serial'])})")
        print("Ask JARVIS: 'phone status', or launch/screenshot from chat (approval-gated).")
        return 0
    if any(d["state"] == "unauthorized" for d in devices):
        print("PHONE FOUND, WAITING FOR SIR: tap ALLOW on the phone's "
              "'Allow USB debugging?' prompt (tick 'Always allow' to skip next time).")
    elif any(d["state"] == "offline" for d in devices):
        print("Phone seen as OFFLINE: unplug/replug the USB cable, or toggle USB debugging "
              "off/on; for Wi-Fi, refresh the port in Wireless debugging and reconnect.")
    elif devices:
        print(f"Devices present but not ready: {devices}")
    else:
        print("NO PHONE SEEN. Checklist:")
        print("  1) Developer options enabled? (About -> tap Build number 7x)")
        print("  2) USB debugging ON (or Wireless debugging ON, same Wi-Fi)")
        print("  3) USB: try another cable/port; tap Allow when prompted")
        print("  4) Wireless: python scripts/pair_phone.py --pair \"<ip:port> <code>\" "
              "(code shown on the phone)")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pair Sir's Android phone to JARVIS via ADB")
    parser.add_argument("--check", action="store_true", help="single diagnostic pass, no waiting")
    parser.add_argument("--wait", type=int, default=120,
                        help="seconds to poll for the Allow tap (default 120)")
    parser.add_argument("--pair", default="",
                        help='wireless pairing: "<ip:port> <6-digit-code>" as shown on the phone')
    parser.add_argument("--connect", default="",
                        help="wireless reconnect target ip:port (already paired)")
    parser.add_argument("--install-adb", action="store_true",
                        help="auto-download platform-tools first if adb is missing")
    args = parser.parse_args(argv)

    if not oscontrol._find_adb():  # noqa: SLF001
        if args.install_adb:
            print("adb missing — auto-downloading official platform-tools...")
            try:
                ensured = oscontrol.ensure_platform_tools(download=True)
                print(f"adb installed: {ensured['adb_path']}")
            except oscontrol.OSControlError as exc:
                print(f"Automatic adb install FAILED: {exc}")
                return 1
        else:
            print("adb NOT FOUND on this machine.")
            print("Automatic fix: python scripts/setup_os_control.py --install")
            print("(downloads official platform-tools into tools/platform-tools/)")
            print(f"Manual: {oscontrol._platform_tools_url()}")
            return 1

    if args.pair:
        parts = args.pair.split()
        if len(parts) != 2:
            print('--pair expects "<ip:port> <code>", e.g. --pair "192.168.1.20:37145 483920"')
            return 2
        out = oscontrol._run_adb(["pair", parts[0], parts[1]], timeout=30)  # noqa: SLF001
        print(f"adb pair: {out.strip()[:200]}")
        out = oscontrol._run_adb(["connect", parts[0]], timeout=30)  # noqa: SLF001
        print(f"adb connect: {out.strip()[:200]}")
    elif args.connect:
        out = oscontrol._run_adb(["connect", args.connect], timeout=30)  # noqa: SLF001
        print(f"adb connect: {out.strip()[:200]}")

    if any(d["state"] == "offline" for d in _devices()):
        try:
            oscontrol._run_adb(["reconnect"], timeout=15)  # noqa: SLF001
            print("Ran 'adb reconnect' for offline device(s).")
        except oscontrol.OSControlError:
            pass

    devices = _devices()
    if _ready(devices) or args.check:
        return report(devices)

    print(f"Waiting up to {args.wait}s for the phone to authorise — "
          "tap ALLOW on the phone when prompted...")
    deadline = time.time() + max(0, args.wait)
    while time.time() < deadline:
        time.sleep(2)
        devices = _devices()
        if _ready(devices):
            break
    return report(devices)


if __name__ == "__main__":
    raise SystemExit(main())
