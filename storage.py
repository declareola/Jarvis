"""Secure storage: where JARVIS keeps everything, who can read it, and the
encrypted-backup path for copies that leave this machine.

Design (docs/STORAGE.md): the PC is the vault. The live SQLite database and
all registers sit in the data directory (0700) on Sir's own disk; secrets
live in three small files (``.env``, ``session_token``, and optionally
``backup_passphrase``), never in the database, never in Git, never in tool
logs. Plain backups in ``data/backups`` give fast local restore. Anything
copied off this machine must first be wrapped by
:func:`create_encrypted_backup` — AES-256-GCM with a PBKDF2-derived key —
so a stolen drive, a synced folder or a cloud bucket only ever holds
ciphertext. The passphrase itself is resolved from the environment or a
0600 file and is never accepted as a tool argument, echoed, or logged.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import db
from config import CONFIG
from security import utc_iso

MAGIC = b"JARVISBK1\n"
_PBKDF2_ITERATIONS = 600_000
_SALT_LEN = 16
_NONCE_LEN = 12
_MIN_PASSPHRASE = 12


class StorageError(Exception):
    pass


def _backups_dir() -> Path:
    folder = CONFIG.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    return folder


def _passphrase_file() -> Path:
    return CONFIG.data_dir / "backup_passphrase"


def passphrase_status() -> dict[str, Any]:
    """Where the backup passphrase comes from — never the value itself."""
    env_value = (os.environ.get("JARVIS_BACKUP_PASSPHRASE") or "").strip()
    if env_value:
        return {"configured": len(env_value) >= _MIN_PASSPHRASE, "source": "environment",
                "length_ok": len(env_value) >= _MIN_PASSPHRASE}
    path = _passphrase_file()
    if path.is_file():
        try:
            value = path.read_text(encoding="utf-8").strip()
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError:
            return {"configured": False, "source": "file_unreadable", "length_ok": False}
        return {"configured": len(value) >= _MIN_PASSPHRASE, "source": "file",
                "length_ok": len(value) >= _MIN_PASSPHRASE,
                "file_mode": oct(mode), "mode_ok": mode == 0o600}
    return {"configured": False, "source": "none", "length_ok": False}


def _resolve_passphrase() -> bytes:
    status = passphrase_status()
    if status["source"] == "environment":
        value = os.environ["JARVIS_BACKUP_PASSPHRASE"].strip()
    elif status["source"] == "file":
        value = _passphrase_file().read_text(encoding="utf-8").strip()
    else:
        raise StorageError(
            "No backup passphrase configured. Set JARVIS_BACKUP_PASSPHRASE in .env or create "
            "data/backup_passphrase (one long passphrase, file mode 0600). JARVIS will not invent "
            "one, and it is never passed through chat or tool arguments.")
    if len(value) < _MIN_PASSPHRASE:
        raise StorageError(
            f"Backup passphrase is too short (minimum {_MIN_PASSPHRASE} characters). "
            "Use a long passphrase — it is the only key to your encrypted backups.")
    return value.encode("utf-8")


def _derive_key(passphrase: bytes, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase, salt, _PBKDF2_ITERATIONS, dklen=32)


def _aesgcm():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    return AESGCM


def create_encrypted_backup() -> dict[str, Any]:
    """Snapshot the database, encrypt it, remove the plaintext snapshot.

    The temporary plaintext lives only inside the 0700 backups directory
    for the duration of the encryption and is deleted immediately after.
    """
    passphrase = _resolve_passphrase()
    plain = db.backup_db()
    plain_path = _backups_dir() / plain["name"]
    try:
        data = plain_path.read_bytes()
    finally:
        try:
            plain_path.unlink(missing_ok=True)
        except OSError:
            pass
    salt = os.urandom(_SALT_LEN)
    nonce = os.urandom(_NONCE_LEN)
    key = _derive_key(passphrase, salt)
    ciphertext = _aesgcm()(key).encrypt(nonce, data, MAGIC)
    stamp = plain["name"][len(db.BACKUP_PREFIX):-3]  # reuse snapshot timestamp
    name = f"{db.BACKUP_PREFIX}{stamp}.db.enc"
    dest = _backups_dir() / name
    dest.write_bytes(MAGIC + salt + nonce + ciphertext)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return {
        "name": name, "size": dest.stat().st_size,
        "plaintext_size": len(data), "created_at": utc_iso(),
        "encryption": "AES-256-GCM, PBKDF2-HMAC-SHA256 (600k iterations)",
        "note": ("This encrypted file is the only backup form that may leave this machine. "
                 "Guard the passphrase separately from the backups — losing it means these "
                 "files are unrecoverable, by design."),
    }


def list_encrypted_backups() -> list[dict[str, Any]]:
    folder = _backups_dir()
    out = []
    for path in sorted(folder.glob(f"{db.BACKUP_PREFIX}*.db.enc"), key=lambda p: p.name, reverse=True):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        out.append({"name": path.name, "size": size,
                    "valid_header": path.read_bytes()[:len(MAGIC)] == MAGIC if size >= len(MAGIC) else False})
    return out


def _validate_enc_name(name: str) -> Path:
    if not isinstance(name, str) or "/" in name or "\\" in name or ".." in name:
        raise StorageError("Invalid backup name.")
    if not (name.startswith(db.BACKUP_PREFIX) and name.endswith(".db.enc")):
        raise StorageError("That file is not an encrypted JARVIS backup (.db.enc).")
    path = _backups_dir() / name
    if not path.is_file():
        raise StorageError("Encrypted backup not found.")
    return path


def decrypt_backup(name: str, passphrase: bytes | None = None) -> dict[str, Any]:
    """Decrypt an encrypted backup back to a plain .db beside it.

    The plaintext output lands in the 0700 backups directory, ready for
    db.restore_backup(). With no explicit passphrase, the configured one
    (env/file) is used. A wrong passphrase fails authentication plainly.
    """
    path = _validate_enc_name(name)
    blob = path.read_bytes()
    header_len = len(MAGIC)
    if len(blob) <= header_len + _SALT_LEN + _NONCE_LEN or blob[:header_len] != MAGIC:
        raise StorageError("Not a JARVIS encrypted backup (bad header); nothing was decrypted.")
    salt = blob[header_len:header_len + _SALT_LEN]
    nonce = blob[header_len + _SALT_LEN:header_len + _SALT_LEN + _NONCE_LEN]
    ciphertext = blob[header_len + _SALT_LEN + _NONCE_LEN:]
    key = _derive_key(passphrase if passphrase is not None else _resolve_passphrase(), salt)
    try:
        data = _aesgcm()(key).decrypt(nonce, ciphertext, MAGIC)
    except Exception as exc:  # noqa: BLE001 - InvalidTag et al. become one plain message
        raise StorageError(
            "Decryption failed: wrong passphrase or the backup file is corrupted. "
            "Nothing was restored.") from exc
    plain_name = name[:-4]
    dest = _backups_dir() / plain_name
    dest.write_bytes(data)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    check = sqlite3.connect(f"file:{dest}?mode=ro", uri=True, timeout=15)
    try:
        row = check.execute("PRAGMA integrity_check").fetchone()
        integrity = row[0] if row else "error"
    finally:
        check.close()
    return {"name": plain_name, "source": name, "size": len(data), "integrity_check": integrity}


def restore_encrypted_backup(name: str) -> dict[str, Any]:
    """Decrypt, integrity-check, then restore over the live database."""
    decrypted = decrypt_backup(name)
    if decrypted["integrity_check"] != "ok":
        raise StorageError("Decrypted backup failed its integrity check; nothing was restored.")
    restored = db.restore_backup(decrypted["name"])
    return {"restored_from": name, "decrypted_name": decrypted["name"], **restored,
            "note": "The decrypted plaintext copy remains in data/backups (0700); delete it once Sir confirms the restored data."}


def _mode_of(path: Path) -> str | None:
    try:
        return oct(stat.S_IMODE(path.stat().st_mode))
    except OSError:
        return None


def _dir_size(path: Path, cap: int = 20_000) -> dict[str, Any]:
    files = 0
    total = 0
    truncated = False
    for root, _dirs, names in os.walk(path):
        for item in names:
            files += 1
            if files > cap:
                truncated = True
                break
            try:
                total += Path(root, item).stat().st_size
            except OSError:
                continue
        if truncated:
            break
    return {"files": files, "bytes": total, "truncated": truncated}


def _disk_free(path: Path) -> dict[str, Any]:
    try:
        import psutil

        usage = psutil.disk_usage(str(path))
        return {"free_bytes": usage.free, "total_bytes": usage.total}
    except Exception:  # noqa: BLE001
        import shutil

        usage = shutil.disk_usage(str(path))
        return {"free_bytes": usage.free, "total_bytes": usage.total}


def storage_report() -> dict[str, Any]:
    """Live inventory of where everything is stored and how well it is protected."""
    db_path = CONFIG.db_path
    problems: list[str] = []
    advice: list[str] = []
    integrity = "unknown"
    journal = "unknown"
    table_count = 0
    if db_path.is_file():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=15)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity = row[0] if row else "error"
            row = conn.execute("PRAGMA journal_mode").fetchone()
            journal = row[0] if row else "unknown"
            table_count = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        finally:
            conn.close()
    else:
        problems.append("Live database file not found — JARVIS has no data yet or the data dir moved.")
    if integrity != "ok":
        problems.append(f"Database integrity_check reports '{integrity}' — take a backup and investigate.")
    token_path = CONFIG.data_dir / "session_token"
    token_mode = _mode_of(token_path)
    if token_path.is_file() and token_mode != "0o600":
        problems.append(f"session_token permissions are {token_mode} (want 0o600).")
    data_mode = _mode_of(CONFIG.data_dir)
    if data_mode not in (None, "0o700"):
        problems.append(f"Data directory permissions are {data_mode} (want 0o700).")
    env_path = Path(".env")
    env_mode = _mode_of(env_path) if env_path.is_file() else None
    if env_path.is_file() and env_mode not in ("0o600", "0o640"):
        advice.append(f".env permissions are {env_mode}; tighten to 0600 so other accounts cannot read your keys.")
    pass_status = passphrase_status()
    encrypted = list_encrypted_backups()
    plain = db.list_backups()
    if not pass_status["configured"]:
        advice.append("No backup passphrase configured — encrypted off-machine backups are unavailable until Sir sets one (JARVIS_BACKUP_PASSPHRASE or data/backup_passphrase).")
    if pass_status["source"] == "file" and not pass_status.get("mode_ok", True):
        problems.append("backup_passphrase file is not mode 0600 — anyone on this machine may read the backup key.")
    if not encrypted:
        advice.append("No encrypted backup exists yet. Create one before copying any backup off this machine (USB, cloud drive, email).")
    latest_plain_age = None
    if plain:
        try:
            latest = db.parse_utc(plain[0]["created_at"])
            latest_plain_age = (datetime.now(timezone.utc) - latest).days
        except Exception:  # noqa: BLE001
            latest_plain_age = None
    if latest_plain_age is not None and latest_plain_age > 7:
        advice.append(f"Newest plain backup is {latest_plain_age} days old — take a fresh backup.")
    approved = []
    for folder in CONFIG.approved_dirs:
        entry = {"path": str(folder), "exists": folder.is_dir()}
        if folder.is_dir():
            entry.update(_dir_size(folder))
        approved.append(entry)
    return {
        "generated_at": utc_iso(),
        "database": {
            "path": str(db_path), "size_bytes": db_path.stat().st_size if db_path.is_file() else 0,
            "tables": table_count, "integrity_check": integrity, "journal_mode": journal,
            "wal_sidecar_bytes": (db_path.with_name(db_path.name + "-wal").stat().st_size
                                  if db_path.with_name(db_path.name + "-wal").exists() else 0),
        },
        "permissions": {
            "data_dir": data_mode, "session_token": token_mode,
            ".env": env_mode, "backup_passphrase_file": _mode_of(_passphrase_file()),
        },
        "backups": {
            "plain_count": len(plain),
            "plain_latest": plain[0] if plain else None,
            "plain_latest_age_days": latest_plain_age,
            "encrypted_count": len(encrypted),
            "encrypted_latest": encrypted[0] if encrypted else None,
            "backups_dir": str(_backups_dir()),
        },
        "passphrase": pass_status,
        "approved_dirs": approved,
        "disk": _disk_free(CONFIG.data_dir if CONFIG.data_dir.is_dir() else Path(".")),
        "problems": problems,
        "advice": advice,
        "architecture": (
            "Local-first vault: live data on this machine's disk in the 0700 data dir; secrets in "
            "three 0600 files outside the database; plain backups for fast local restore; "
            "AES-encrypted backups as the only form allowed off-machine. See docs/STORAGE.md."
        ),
    }
