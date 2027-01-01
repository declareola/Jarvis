"""One-time Google authorisation for JARVIS (Gmail/Calendar/Drive/Sheets).

    python scripts/connect_google.py            # opens browser, loopback sign-in
    python scripts/connect_google.py --dry-run  # prints the auth URL + steps only
    python scripts/connect_google.py --manual   # paste the code yourself (headless)

Prerequisite (Google's rules — ~5 minutes, once): a Desktop-app OAuth
client. Steps are in docs/APP_INTEGRATIONS.md; the client_id/secret go in
data/google_client.json (or GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET env).
The refresh token is stored in data/google_token.json (0600, gitignored) —
JARVIS then refreshes access tokens itself forever, no more prompts.
"""

from __future__ import annotations

import argparse
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import appsync  # noqa: E402


def _finish_manual(client_id: str, verifier: str) -> int:
    print("Open this URL, sign in, approve, then copy the 'code' from the "
          "redirected address bar (it will look broken — that is normal):")
    state = secrets.token_urlsafe(16)
    import base64
    import hashlib

    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    print(appsync.build_google_auth_url(client_id, state=state, code_challenge=challenge))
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
    appsync.exchange_code("google", code, verifier)
    print("Google authorised. JARVIS can now use Gmail/Calendar/Drive/Sheets.")
    return 0


def _finish_loopback(client_id: str, verifier: str, challenge: str, state: str, auth_url: str) -> int:
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if qs.get("state", [""])[0] != state:
                self._reply(400, "State mismatch — refused. Close this tab and retry.")
                result["error"] = "state mismatch"
                return
            if qs.get("error"):
                self._reply(400, f"Authorisation refused: {qs['error'][0]}")
                result["error"] = qs["error"][0]
                return
            code = qs.get("code", [""])[0]
            try:
                appsync.exchange_code("google", code, verifier)
                result["ok"] = True
                self._reply(200, "JARVIS is connected to Google. You can close this tab "
                                 "and ask JARVIS: 'google status'.")
            except appsync.AppSyncError as exc:
                result["error"] = str(exc)
                self._reply(500, f"Token exchange failed: {exc}")

        def _reply(self, code: int, text: str):
            body = f"<html><body style='font-family:sans-serif'><h2>{text}</h2></body></html>".encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 8766), Handler)
    timer = threading.Timer(300, server.shutdown)
    timer.start()
    print("Opening your browser for Google sign-in (approve the JARVIS scopes)...")
    print(f"If it does not open, visit:\n{auth_url}")
    try:
        webbrowser.open(auth_url)
    except Exception:  # noqa: BLE001 - manual URL already printed
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAborted by Sir — nothing stored unless the exchange already completed.")
        return 1
    finally:
        timer.cancel()
    if result.get("ok"):
        print("Google authorised. Tokens saved to data/google_token.json (0600).")
        return 0
    print(f"Authorisation did not complete: {result.get('error', 'timed out after 5 minutes')}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect Google Workspace to JARVIS")
    parser.add_argument("--dry-run", action="store_true", help="print auth URL + steps, contact nobody")
    parser.add_argument("--manual", action="store_true", help="paste-the-code mode (no loopback server)")
    args = parser.parse_args(argv)

    client_id, _secret, source = appsync.load_client("google")
    verifier, challenge = appsync.pkce_pair()
    state = secrets.token_urlsafe(16)
    auth_url = appsync.build_google_auth_url(client_id or "YOUR_CLIENT_ID",
                                             state=state, code_challenge=challenge)
    if args.dry_run:
        print("Dry run — no network calls, nothing stored.")
        print(f"Client: {'configured via ' + source if client_id else 'NOT configured yet'}")
        print(f"Auth URL:\n{auth_url}\n")
        for step in appsync.google_status()["steps"]:
            print(step)
        return 0
    if not client_id:
        print("No Google client credentials found (env GOOGLE_CLIENT_ID/SECRET or "
              "data/google_client.json). Setup steps:")
        for step in appsync.google_status()["steps"]:
            print(step)
        return 1
    try:
        if args.manual:
            return _finish_manual(client_id, verifier)
        return _finish_loopback(client_id, verifier, challenge, state, auth_url)
    except appsync.AppSyncError as exc:
        print(f"Failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
