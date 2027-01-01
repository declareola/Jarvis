"""Shared loopback OAuth helper for the social connect scripts.

Each platform differs in URLs/scopes/token endpoint, but the dance is the
same: build an authorise URL (PKCE where supported), open the browser,
receive the code on a 127.0.0.1 callback, exchange it, store the token.
This module owns the server + manual-paste plumbing; the per-platform
scripts supply only their platform name.
"""

from __future__ import annotations

import secrets
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable


def _reply(handler: BaseHTTPRequestHandler, code: int, text: str) -> None:
    body = (f"<html><body style='font-family:sans-serif'><h2>{text}</h2>"
            "</body></html>").encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def serve_callback(port: int, expected_state: str, label: str,
                   exchange: Callable[[str], None], timeout: int = 300) -> int:
    """Run the loopback server until the provider redirects back.
    Returns 0 on success (exchange completed), 1 otherwise."""
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):  # noqa: N802
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if expected_state and qs.get("state", [""])[0] != expected_state:
                _reply(self, 400, "State mismatch — refused. Close this tab and retry.")
                result["error"] = "state mismatch"
                return
            if qs.get("error"):
                desc = qs.get("error_description", qs["error"])[0]
                _reply(self, 400, f"Authorisation refused: {desc}")
                result["error"] = desc
                return
            code = qs.get("code", [""])[0]
            if not code:
                _reply(self, 400, "No code in the redirect — retry the connect script.")
                result["error"] = "no code"
                return
            try:
                exchange(code)
                result["ok"] = True
                _reply(self, 200, f"JARVIS is connected to {label}. You can close this tab.")
            except Exception as exc:  # noqa: BLE001 - surface platform error plainly
                result["error"] = str(exc)
                _reply(self, 500, f"Token exchange failed: {exc}")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    timer = threading.Timer(timeout, server.shutdown)
    timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAborted by Sir — nothing stored unless the exchange already completed.")
        return 1
    finally:
        timer.cancel()
    if result.get("ok"):
        print(f"{label} authorised and tokens saved.")
        return 0
    print(f"Authorisation did not complete: {result.get('error', f'timed out after {timeout}s')}")
    return 1


def manual_code(label: str, auth_url: str, exchange: Callable[[str], None]) -> int:
    """Paste-the-code fallback for headless/odd setups."""
    print(f"Open this URL, sign in to {label}, approve, then copy the 'code' from the "
          "redirected address bar (it will look broken — that is normal):")
    print(auth_url)
    try:
        code = input("Paste the code (or full redirect URL): ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted — nothing stored.")
        return 1
    if code.startswith("http"):
        code = urllib.parse.parse_qs(urllib.parse.urlparse(code).query).get("code", [""])[0]
    if not code:
        print("No code found — nothing stored.")
        return 1
    exchange(code)
    print(f"{label} authorised and tokens saved.")
    return 0


def run_connect(platform: str, redirect_port: int, args) -> int:
    """Shared main() body for scripts/connect_<platform>.py."""
    import social  # noqa: PLC0415 - scripts import after sys.path setup

    label = social.PLATFORMS[platform]["label"]
    client_id, _secret, source = social.load_client(platform)
    verifier, challenge = social.pkce_pair_for(platform)
    state = secrets.token_urlsafe(16)
    auth_url = social.build_auth_url(platform, client_id or "YOUR_CLIENT_ID",
                                     state=state, code_challenge=challenge)
    if getattr(args, "dry_run", False):
        print("Dry run — no network calls, nothing stored.")
        print(f"Client: {'configured via ' + source if client_id else 'NOT configured yet'}")
        print(f"Auth URL:\n{auth_url}\n")
        for step in social.platform_status(platform)["steps"]:
            print(step)
        return 0
    if not client_id:
        print(f"No {label} client credentials found (env or "
              f"data/{platform}_client.json). Setup steps:")
        for step in social.platform_status(platform)["steps"]:
            print(step)
        return 1

    def exchange(code: str) -> None:
        social.exchange_code(platform, code, verifier)

    try:
        if getattr(args, "manual", False):
            return manual_code(label, auth_url, exchange)
        print(f"Opening your browser for {label} sign-in...")
        print(f"If it does not open, visit:\n{auth_url}")
        try:
            webbrowser.open(auth_url)
        except Exception:  # noqa: BLE001 - URL already printed
            pass
        return serve_callback(redirect_port, state, label, exchange)
    except Exception as exc:  # noqa: BLE001 - plain failure, platform text preserved
        print(f"Failed: {exc}")
        return 1
