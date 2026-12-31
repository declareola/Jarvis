# Security

Storage architecture (where everything lives across devices and years, backup tiers
and passphrase custody): see [`docs/STORAGE.md`](docs/STORAGE.md). Short version: the PC
is the vault; plain backups stay on it; anything copied off-machine travels only as an
AES-256-GCM encrypted backup whose passphrase never passes through chat, logs or Git.

| Threat | Control |
|---|---|
| Backup files stolen (USB, synced folder, cloud drive) | Only encrypted backups (.db.enc, AES-256-GCM + PBKDF2) may leave the machine; plain backups never leave the 0700 data dir; the passphrase lives in env/0600 file, never in chat or logs |
| Cloud instance treated as the database | Cloud mode stores data in ephemeral /tmp; documented as a viewer surface, not the vault (docs/STORAGE.md) |
| Loose file permissions exposing secrets/data | data dir 0700, session_token/passphrase/backups 0600; storage_report flags drift live |
| Hidden instructions in web pages, files or email | Treat as data. Risky tools still need approval |
| Model deletes or overwrites files | Approved folders, approval, keep a backup copy |
| Other devices or websites reaching JARVIS | Bind to localhost by default, require a session token, check the request origin |
| Guessing the token (web/phone) | Per-device lockout: after `JARVIS_AUTH_MAX_FAILURES` wrong tokens, HTTP 429 for `JARVIS_AUTH_LOCKOUT_SECONDS`; lockouts are written to the security-events log |
| Clickjacking, sniffing, mixed content | `X-Frame-Options: DENY`, CSP `default-src 'self'` with `frame-ancestors 'none'`, `nosniff`, `no-referrer`, HSTS over HTTPS; API responses are `Cache-Control: no-store` |
| Private data lingering on a phone | The PWA service worker caches only the app shell — API responses are never cached; offline chat sits in `localStorage` on Sir's own device until sent |
| Scheduled-job endpoint abused | `/api/cron/tick` is disabled until `JARVIS_CRON_SECRET`/`CRON_SECRET` is set, then requires that secret (constant-time compare) |
| News feeds as an attack path | Feeds are fetched through the SSRF guard (public http/https only, re-checked after redirects); headlines are data, injection-like text is flagged, and breaking detection never triggers tools |
| Leaked keys | `.env` excluded from Git |
| Lost laptop | Device encryption and Windows password |
| Unsafe third-party code | Review before installing, pin versions |
| Private data sent online | Search queries leave the PC, so keep client and manuscript text out of them |

## Approval screen must show
The action, the target, the full content to be written or sent, and Approve or Cancel. The default is Cancel.
