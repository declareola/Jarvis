# Social Platforms — LinkedIn · X · Facebook/Instagram · YouTube · TikTok

JARVIS performs **CRUD on Sir's social accounts through their official
APIs** (`social.py`): read profiles/posts/videos, publish, update,
delete, upload. Every write is approval-gated (preview → Sir approves →
logged), secret-screened, and stoppable by the safety plane.

**The one honest boundary:** each platform requires Sir's own developer
app + a one-time browser sign-in — their security model, the same as
Google/Microsoft. Some also require platform program approval/audit
before public posting (noted per platform). No software can shortcut
those; everything after them is automatic (token refresh included).

Setup is identical in shape: create the app → paste credentials into
`data/<platform>_client.json` (templates were scaffolded by
`scripts/setup_os_control.py --install`; placeholders are detected and
never read as configured) → run the connect script → sign in.

## CRUD surface

| Platform | Read (free) | Create | Update | Delete | Write tools (gated) |
|---|---|---|---|---|---|
| LinkedIn | `linkedin_profile`, `linkedin_my_posts` | `linkedin_post_create` | — (platform has no edit API) | `linkedin_post_delete` | post/delete |
| X | `x_profile`, `x_my_tweets` | `x_post_create` | — | `x_post_delete` | post/delete |
| Facebook Page | `meta_pages` | `fb_page_post_create` | — | (Dashboard/API limited) | page post |
| Instagram | (via publish flow) | `ig_publish` (photo, 2-step) | — | — | publish |
| YouTube | `youtube_me`, `youtube_my_videos` | `youtube_upload` (resumable, approved files only) | `youtube_update_video` | `youtube_delete_video` | update/delete/upload |
| TikTok | `tiktok_profile` | `tiktok_publish` (FILE_UPLOAD) | — | — | publish |

Aggregate state any time: *"social status"* (`social_status`) or the
Mission Control Devices card. Credentials/tokens live only in
`data/*_client.json` / `data/*_token.json` (0600, gitignored).

## Per-platform one-time setup

### LinkedIn — `scripts/connect_linkedin.py` (redirect :8768)
1. <https://www.linkedin.com/developers/apps> → Create app.
2. **Auth**: add redirect `http://127.0.0.1:8768/callback`; copy Client ID + Primary Client Secret → `data/linkedin_client.json`.
3. **Products**: request e.g. *Share on LinkedIn*, *Sign In with LinkedIn*. Posting to members may require LinkedIn's program approval — until granted, LinkedIn's own error surfaces plainly; reads work under basic approval.

### X (Twitter) — `scripts/connect_x.py` (redirect :8769)
1. <https://developer.x.com> → Project → App → Settings: **Read and Write** permissions; OAuth 2.0 redirect `http://127.0.0.1:8769/callback`.
2. Copy Client ID + Secret → `data/x_client.json`. (X API access tiers and fees are set by X; sandbox/read tiers are limited.)
3. Run the connect script, approve the `tweet.read/write + users.read` scopes.

### Facebook Page + Instagram — `scripts/connect_meta.py` (redirect :8770)
1. <https://developers.facebook.com> → Create App → copy App ID + App Secret → `data/meta_client.json`.
2. App settings: add redirect `http://127.0.0.1:8770/callback`.
3. For Instagram: link an **Instagram Business/Creator** account to a Facebook Page (Meta Business settings).
4. Public posting beyond Sir's own assets requires **Meta App Review**; with Sir's own Page/IG the sandbox flow works end-to-end. Page access tokens are used internally only — JARVIS never returns or logs them.

### YouTube — `scripts/connect_youtube.py` (redirect :8771)
1. Re-use the Google project from `docs/APP_INTEGRATIONS.md` (`data/google_client.json` is picked up automatically) or use `data/youtube_client.json`.
2. Enable **YouTube Data API v3** for that project.
3. Connect with the Google account that owns the channel. Uploads default to **private**; only files inside JARVIS approved folders (or `data/`) can be uploaded, ≤512MB.

### TikTok — `scripts/connect_tiktok.py` (redirect :8772)
1. <https://developers.tiktok.com> → Create app; add **Login Kit** + **Content Posting API**; redirect `http://127.0.0.1:8772/callback`; copy client_key + secret → `data/tiktok_client.json`.
2. **Audit reality:** unaudited apps can only post privately/self-only within TikTok's sandbox limits; public posting needs TikTok's app audit. JARVIS surfaces TikTok's verdict plainly either way.

## Safety notes

- Every create/update/delete/upload shows Sir the exact preview first; secret-like text is screened and refused before approval is even proposed.
- Page/IG tokens never appear in tool results, approvals or logs; `meta_pages` strips them by construction.
- Revoke anytime: delete `data/<platform>_token.json` and re-run the connect script, or revoke at the platform's developer console.
