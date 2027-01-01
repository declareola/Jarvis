"""JARVIS node agent: the device-side half of OS control.

Run this on Sir's PC (or on the phone under Termux) and JARVIS — running
anywhere, e.g. on the always-on machine — can control this device through
the approval-gated ``node_run`` tool.

    python node_agent.py                     # localhost:8765 (safest)
    python node_agent.py --port 8765         # same, explicit
    python node_agent.py --host 0.0.0.0      # LAN/VPN only — see warning

Security model (read before binding beyond localhost):
- Every request needs the node token (``X-Jarvis-Token`` header). The token
  *is* authority over this device — treat it like a password.
- Token resolution: ``--token`` flag, else ``$JARVIS_NODE_TOKEN``, else a
  generated token persisted at ``data/node_token.txt`` (0600). Copy that
  token into JARVIS's environment (``JARVIS_NODE_TOKEN``) or
  ``data/node_config.json`` on the JARVIS machine. Never commit it.
- Default bind is 127.0.0.1: the agent then only serves JARVIS running on
  this same machine (local mode needs no agent at all — the agent exists
  for *other* devices). Binding a LAN address exposes OS control to your
  whole network: use only on a trusted LAN or VPN, never port-forwarded
  to the internet.
- JARVIS-side, every action still passes Sir's approval gate first; the
  node itself simply executes what an authenticated caller asks.

Requires only the standard library plus the same optional packages as the
local adapters (psutil / PyAutoGUI / pygetwindow / pynput — see
``scripts/setup_os_control.py``). Missing capabilities fail plainly.
"""

from __future__ import annotations

import argparse
import base64
import hmac
import io
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import oscontrol  # noqa: E402


def _token_path() -> Path:
    return Path(__file__).parent / "data" / "node_token.txt"


def resolve_token(cli_token: str | None) -> tuple[str, str]:
    if cli_token:
        return cli_token, "--token flag"
    env = (os.environ.get("JARVIS_NODE_TOKEN") or "").strip()
    if env:
        return env, "$JARVIS_NODE_TOKEN"
    path = _token_path()
    if path.exists():
        return path.read_text(encoding="utf-8").strip(), str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return token, f"generated -> {path}"


_DISPATCH = {
    "system_info": lambda p: oscontrol.system_info(),
    "list_processes": lambda p: oscontrol.list_processes(int(p.get("limit") or 50)),
    "window_list": lambda p: oscontrol.window_list(),
    "launch_app": lambda p: oscontrol.launch_app(str(p.get("target") or "")),
    "focus_window": lambda p: oscontrol.focus_window(str(p.get("title") or "")),
    "type_text": lambda p: oscontrol.type_text(str(p.get("text") or "")),
    "press_keys": lambda p: oscontrol.press_keys(list(p.get("keys") or [])),
    "click": lambda p: oscontrol.click(int(p.get("x") or 0), int(p.get("y") or 0),
                                       str(p.get("button") or "left")),
    "open_url": lambda p: oscontrol.open_url(str(p.get("url") or "")),
}


def _node_screenshot() -> dict[str, Any]:
    gui = oscontrol._require_gui("pyautogui", "PyAutoGUI")  # noqa: SLF001 - same package
    buffer = io.BytesIO()
    gui.screenshot().save(buffer, format="PNG")
    data = buffer.getvalue()
    out: dict[str, Any] = {"source": "node machine", "bytes": len(data)}
    if len(data) <= 4_000_000:
        out["screenshot_base64"] = base64.b64encode(data).decode("ascii")
    else:
        out["screenshot_note"] = "Capture exceeds 4MB transfer cap; not sent."
    return out


def make_handler(token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _send(self, code: int, payload: dict[str, Any]):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorised(self) -> bool:
            given = self.headers.get("X-Jarvis-Token") or ""
            return hmac.compare_digest(given, token)

        def do_GET(self):  # noqa: N802 - stdlib naming
            if self.path != "/status":
                self._send(404, {"error": "not found"})
                return
            if not self._authorised():
                self._send(401, {"error": "unauthorised — missing/bad node token"})
                return
            self._send(200, {"node": "jarvis-node-agent", "version": 1,
                             "actions": sorted(_DISPATCH) + ["screenshot"],
                             "capabilities": oscontrol.capabilities()["local"]})

        def do_POST(self):  # noqa: N802 - stdlib naming
            if self.path != "/action":
                self._send(404, {"error": "not found"})
                return
            if not self._authorised():
                self._send(401, {"error": "unauthorised — missing/bad node token"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                self._send(400, {"error": "invalid JSON body"})
                return
            action = str(payload.get("action") or "")
            params = payload.get("params") or {}
            if not isinstance(params, dict):
                self._send(400, {"error": "params must be an object"})
                return
            try:
                if action == "screenshot":
                    result = _node_screenshot()
                elif action in _DISPATCH:
                    result = _DISPATCH[action](params)
                else:
                    self._send(400, {"error": f"unknown action '{action}'"})
                    return
            except oscontrol.OSControlError as exc:
                self._send(400, {"error": str(exc)})
                return
            except Exception as exc:  # noqa: BLE001 - report plainly, never stack-trace secrets
                self._send(500, {"error": f"{action} failed ({exc.__class__.__name__})"})
                return
            self._send(200, result)

    return Handler


def serve(host: str, port: int, token: str) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(token))
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS node agent (device-side OS control)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (default 127.0.0.1; use 0.0.0.0 only on trusted LAN/VPN)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default=None, help="node token (else $JARVIS_NODE_TOKEN or generated file)")
    args = parser.parse_args(argv)
    token, source = resolve_token(args.token)
    server = serve(args.host, args.port, token)
    print(f"JARVIS node agent on http://{args.host}:{server.server_address[1]}")
    print(f"Token source: {source}")
    print("Pairing (on the JARVIS machine): set JARVIS_NODE_URL="
          f"http://{args.host}:{server.server_address[1]} and JARVIS_NODE_TOKEN=<token above>.")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("WARNING: bound beyond localhost — anyone on this network with the token "
              "controls this device. Trusted LAN/VPN only; never port-forward to the internet.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nNode agent stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
