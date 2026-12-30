# Security

| Threat | Control |
|---|---|
| Hidden instructions in web pages, files or email | Treat as data. Risky tools still need approval |
| Model deletes or overwrites files | Approved folders, approval, keep a backup copy |
| Other devices or websites reaching JARVIS | Bind to localhost, require a session token, check the request origin |
| Leaked keys | `.env` excluded from Git |
| Lost laptop | Device encryption and Windows password |
| Unsafe third-party code | Review before installing, pin versions |
| Private data sent online | Search queries leave the PC, so keep client and manuscript text out of them |

## Approval screen must show
The action, the target, the full content to be written or sent, and Approve or Cancel. The default is Cancel. Reminder edits and deletion also use this gate; relative reminder deadlines are frozen when the preview is created.

Local token bootstrap uses a same-origin POST and explicit loopback origin/Host checks. It is not an unauthenticated GET endpoint.
