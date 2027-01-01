# Connected Apps — Google & Microsoft (one-time setup, then automatic)

JARVIS speaks to Google Workspace and Microsoft 365 through their
**official OAuth2 APIs** (`appsync.py`): Gmail, Calendar, Drive, Sheets,
Outlook, OneDrive. Google and Microsoft require Sir's own app registration
and a one-time browser sign-in — that is *their* security model. After
that single sign-in, everything is automatic: JARVIS refreshes tokens
itself and works continuously.

## What is automatic vs what only Sir can do

| Step | Who | Why |
|---|---|---|
| Downloads adb + Python libraries | **Automatic** (`--install` / "set yourself up") | No human input needed |
| Pairing diagnosis + repairs | **Automatic** (`phone_doctor`, `pair_phone.py`) | Scriptable |
| Tap "Allow" on the phone / read pairing code | **Sir only** | Android's own lock — no software may bypass it |
| Create Google/Microsoft app registration | **Sir only** | Only the account holder can create credentials |
| Sign in + approve scopes in browser | **Sir only** (≈30 seconds) | OAuth consent must come from the account holder |
| Token refresh forever after | **Automatic** | Refresh token stored in `data/*_token.json` (0600) |

**"All other apps"**: every app installed on Sir's phone or PC is
reachable through OS control (launch/focus/type/click/screenshot via
ADB or the node agent); web apps work through JARVIS's browser tools
with Sir's browser sessions. This file covers the two API suites.

## Google (Gmail · Calendar · Drive · Sheets) — ~5 minutes once

1. Go to <https://console.cloud.google.com> → create/select a project
   (e.g. "Jarvis").
2. **APIs & Services → Library**: enable **Gmail API**, **Google Calendar
   API**, **Google Drive API**, **Google Sheets API**.
3. **OAuth consent screen**: External → fill app name/support email →
   add **Sir's Google account** under *Test users* (keeps it private —
   no Google verification needed for personal use).
4. **Credentials → Create credentials → OAuth client ID → Desktop app**
   → Create → copy **client_id** and **client_secret** (or download JSON).
5. Put them on the JARVIS machine — either file `data/google_client.json`:
   ```json
   {"client_id": "...", "client_secret": "..."}
   ```
   or environment variables `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`.
6. Connect (browser opens by itself, loopback+PKCE):
   ```bash
   python scripts/connect_google.py
   ```
   Sign in, approve. Token saved to `data/google_token.json`.
   Headless alternative: `--manual` (paste-the-code).
7. Verify in chat: **"google status"** → *authorised*, then *"search my
   Gmail for invoices"*, *"list my Drive files"*, *"what's on my
   calendar tomorrow?"*. Sends/creates/appends ask approval first.

Scopes granted (minimal): `gmail.readonly`, `gmail.send`,
`gmail.compose` (drafts), `calendar.events`, `drive.metadata.readonly`,
`spreadsheets`. Revoke anytime at <https://myaccount.google.com/permissions>.

## Microsoft (Outlook · OneDrive) — ~5 minutes once

1. <https://portal.azure.com> → **Microsoft Entra ID → App registrations
   → New registration**. Name: "Jarvis". Supported account types: choose
   to match Sir's account (personal Microsoft accounts work too).
2. **Redirect URI** (Web platform): `http://127.0.0.1:8767/callback`
   — exact string; the connect script uses this port.
3. **API permissions → Add → Microsoft Graph (delegated)**:
   `Mail.Read`, `Mail.Send`, `Calendars.ReadWrite`, `Files.Read.All`,
   `User.Read`. (`offline_access` is added by the script's scope list.)
4. **Certificates & secrets → New client secret** → copy the secret
   *value* now (shown once). Note the **Application (client) ID**.
5. Save `data/microsoft_client.json` (or env `MICROSOFT_CLIENT_ID` /
   `MICROSOFT_CLIENT_SECRET`):
   ```json
   {"client_id": "...", "client_secret": "..."}
   ```
6. Connect:
   ```bash
   python scripts/connect_microsoft.py
   ```
   Sign in, consent. Token saved to `data/microsoft_token.json`.
7. Verify: **"microsoft status"** → *authorised*, then *"list my Outlook
   inbox"*, *"what's in my OneDrive root?"*.

## Phone pairing — the automatic path

```bash
python scripts/setup_os_control.py --install   # Python libs + AUTO-DOWNLOADS adb
python scripts/pair_phone.py                   # diagnosis + guided pairing
```

- Wireless (Android 11+): phone shows IP:port + 6-digit code under
  Developer options → Wireless debugging → *Pair device with pairing
  code*. Run
  `python scripts/pair_phone.py --pair "<ip:port> <code>"` — the script
  pairs, connects, and probes the phone end-to-end.
- USB: plug in, tap **Allow**, script sees it instantly.
- Phone still not connecting? Ask JARVIS **"phone doctor"** — it runs
  the checks, attempts safe repairs (adb server restart, offline
  reconnect), and names the one remaining tap that is Sir's.

## Safety & secrets

- Client secrets + refresh tokens live only in `data/*_client.json` /
  `data/*_token.json` (0600, gitignored) or environment variables —
  never in the database, Git, logs, or chat.
- Reads are free (L1). **Sends, drafts, calendar creates and sheet
  appends are approval-gated (L3)** with secret-content screening;
  the safety plane's emergency stop blocks them too.
- Rotate/revoke: delete the token file + re-run the connect script, or
  revoke at the Google/Microsoft permission pages above.

## JARVIS tools

Reads: `google_status`, `microsoft_status`, `gmail_search`, `gmail_read`,
`gcal_list`, `gdrive_list`, `gdrive_search`, `gsheets_read`,
`outlook_list`, `onedrive_list`, `phone_doctor`.
Approval-gated: `gmail_draft`, `gmail_send`, `gcal_create`,
`gsheets_append`, `os_setup_run` (the automatic installer).
