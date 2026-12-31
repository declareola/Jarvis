# JARVIS storage — where everything lives, and how it stays safe

## Short answer

JARVIS stores everything **on Sir's own machine first** — one local vault,
not in the cloud. The live database, all registers (memory, investigations,
evidence, finance, projects…), backups and secrets sit in a private data
directory that only Sir's account can read. Copies that leave the machine
(USB stick, cloud drive, a second computer) travel **only as encrypted
backups** — AES-256-GCM files that are useless without Sir's passphrase,
which itself never passes through chat, tool calls, logs or Git. The cloud
(Vercel) copy is a *viewer*: it serves the app shell and can talk to a
JARVIS running on the PC, but it is not the vault and must never be treated
as the place where the data lives.

## The map — what lives where

| Thing | Where | Protection |
| --- | --- | --- |
| Live database (all registers, memories, logs, approvals) | `data/jarvis.db` (SQLite, WAL mode) | Data dir mode `0700`; integrity-checked; backed up (below) |
| Secrets: API keys, model/search/HA tokens | `.env` in the project folder | Git-ignored; tighten to mode `0600`; never copied into the database, exports of secrets, or chat |
| Session token (web/phone login) | `data/session_token` | Mode `0600`, generated at first run; delete + restart to rotate |
| Backup passphrase | `JARVIS_BACKUP_PASSPHRASE` env **or** `data/backup_passphrase` | Mode `0600` file; never a tool argument, never logged, never in Git |
| Plain backups (fast local restore) | `data/backups/jarvis-backup-*.db` | Same `0700` vault; consistent online snapshots via SQLite's backup API |
| **Encrypted backups (off-machine copies)** | `data/backups/jarvis-backup-*.db.enc` | AES-256-GCM, PBKDF2-HMAC-SHA256 ×600k; salt+nonce per file; `0600` |
| Sir's documents JARVIS may read/write | Approved folders (`JARVIS_APPROVED_DIRS`) | Path-confined tools + approval gates; indexed into FTS/Semantic stores inside the DB |
| Data export bundle (JSON) | Wherever Sir downloads it | Contains everything in `DATA_TABLES` — handle as a secret; encrypt before storing |
| Phone PWA cache | The phone's browser storage | App shell only; API responses are `no-store`, never cached |
| Vercel/cloud copy | `/tmp/jarvis-data` on the serverless instance | **Ephemeral by design** — see "the cloud honesty note" below |

## The five protections

1. **Permissions.** `data/` is `0700`, `session_token` and the passphrase
   file are `0600`, backups are `0600`. `storage_report` measures this live
   and flags anything looser (see `storage.py`).
2. **Git exclusion.** `.env`, `data/`, `*.db`, session tokens and approved
   folders are all in `.gitignore`. Backups and databases can never be
   committed by accident; only code and documentation live in Git.
3. **Encryption for anything that leaves.** `create_encrypted_backup`
   snapshots the database, encrypts it, and deletes the plaintext snapshot
   immediately (the temporary file exists only inside the `0700` backups
   directory for the duration of the operation). File format:
   `JARVISBK1` magic + 16-byte salt + 12-byte nonce + AES-256-GCM
   ciphertext. Wrong passphrase → authentication failure, plain message,
   nothing restored. There is no recovery backdoor — losing the passphrase
   means losing those backups, which is precisely what makes them safe.
4. **Integrity.** SQLite `integrity_check` on every backup/restore, SHA-256
   file-integrity baselines for approved folders, and a verification step
   inside encrypted restore *before* the live database is swapped.
5. **Access control around the data.** Localhost binding by default, session
   token + origin checks, per-device lockout with a security-event log,
   hardened response headers, approval gates on every write/delete/restore,
   and a secret-content pre-gate scan that refuses passwords, card/bank
   numbers and ID numbers before they can be persisted anywhere — including
   in tool logs and approval previews. (Details: `SECURITY.md`.)

## The 3-2-1 rule, adapted for Sir

- **3 copies:** the live database + a plain local backup + at least one
  encrypted copy off the machine.
- **2 kinds of media:** internal disk + USB/external drive (or a cloud
  folder holding *only* `.enc` files).
- **1 off-site:** the encrypted copy kept away from the PC (second drive at
  another location, or cloud storage containing nothing but ciphertext).

Cadence that works with JARVIS's own tools: ask JARVIS weekly to
*"storage report"*, then *"create encrypted backup"*, then copy the new
`.db.enc` to the off-machine location. Keep the last three generations.
Plain backups on the PC are for same-day mistakes (delete the wrong thing,
restore in a minute); encrypted backups are for theft, fire and disk death.

## Passphrase custody — the one secret that guards all the others

- One long passphrase (12+ characters; a sentence works well). Set it once:
  either `JARVIS_BACKUP_PASSPHRASE=…` in `.env`, or a file
  `data/backup_passphrase` containing only the passphrase, mode `0600`.
- Store a copy **separately from the backups**: a password manager, or a
  sealed envelope with the will/papers. Never in the same folder, drive or
  cloud account as the `.enc` files.
- Change it by simply creating new backups with the new passphrase
  (old files keep working with the old one — decrypt accepts an explicit
  passphrase internally; the tool path always uses the configured one).
- Why JARVIS never accepts it in chat: tool arguments are written to the
  action log. A passphrase typed to the assistant would become a permanent
  record. Env/file resolution keeps it out of every log and preview.

## Restore procedures

- **Mistake on the PC (fast path):** `restore_backup` swaps in the newest
  plain backup after an integrity check (Mission Control / existing API).
- **New machine / disaster (encrypted path):** copy a `.db.enc` into
  `data/backups/`, then approve `restore_encrypted_backup` — it decrypts
  (configured passphrase), integrity-checks, and only then replaces the
  live database. The decrypted plaintext stays in the `0700` backups
  folder; delete it once Sir confirms the restored data.
- **Quarterly drill (no risk):** decrypt the newest encrypted backup
  (`storage.decrypt_backup`) and confirm `integrity_check == ok` and the
  table count looks right. This proves the copy *and* the passphrase still
  work, without touching the live database.

## The cloud honesty note

In cloud mode (`vercel.json`) the data directory is `/tmp/jarvis-data` —
serverless `/tmp` is per-instance and ephemeral. Code running there cannot
promise persistence, and JARVIS does not pretend otherwise: **treat the
cloud deployment as a viewer/remote-control surface for the JARVIS running
on Sir's PC, not as a database.** Anything created against a cloud instance
lives only as long as that warm instance. The encrypted-backup mechanism
above is the only sanctioned way data moves between machines — copy
`.db.enc` files deliberately, never sync raw `data/` folders, and never put
the passphrase in the same place as the backups.

## Future scaling path (without changing the security model)

- **More years of data:** SQLite in WAL mode comfortably serves a
  single-user JARVIS into the tens of gigabytes. No action needed.
- **True multi-device live sync:** if Sir ever needs concurrent writes from
  PC + phone + cloud, the migration is to PostgreSQL (e.g. Supabase) with
  the same schema — every read/write already flows through `db.py`, so the
  data layer is the only thing that changes. TLS + provider credentials in
  `.env`; the local encrypted-backup habit carries over unchanged
  (`pg_dump` → same `.enc` wrapper).
- **Document vault at scale:** approved folders can move to object storage
  later behind the same path-confined tools; indexes stay in the database.
- **Keys never move:** `.env` / token / passphrase custody and the
  never-in-chat rule stay exactly as they are at any scale.

## Sir's one-time setup checklist

1. Turn on full-disk encryption (BitLocker / FileVault) — protects the
   vault at rest if the laptop is stolen while off.
2. Set the backup passphrase (`JARVIS_BACKUP_PASSPHRASE` in `.env`, or
   `data/backup_passphrase` at mode `0600`) and store a separate copy.
3. Tighten `.env` to mode `0600`.
4. Run *"storage report"* in JARVIS — confirm no problems, passphrase
   configured, disk free looks healthy.
5. Run *"create encrypted backup"*, copy the `.db.enc` off-machine
   (the 3-2-1 rule), and run one decrypt-only drill.

## Code map

- `storage.py` — passphrase resolution/custody checks, encrypted
  create/list/decrypt/restore, live `storage_report`
  (database, permissions, backups, approved dirs, disk).
- `db.py` — `backup_db` / `list_backups` / `restore_backup` (plain path),
  `export_all` / `wipe_all` over `DATA_TABLES`.
- Tools: `storage_report`, `create_encrypted_backup` (approval-gated),
  `restore_encrypted_backup` (approval-gated). Endpoints:
  `GET /api/storage/report`, `POST /api/storage/encrypted-backup`,
  `POST /api/storage/restore-encrypted`. Mission Control storage card.
- Tests: `tests/test_storage.py` (crypto round-trip, wrong-passphrase
  refusal, plaintext-snapshot removal, permission flagging, encrypted
  restore recovery, API gates).
