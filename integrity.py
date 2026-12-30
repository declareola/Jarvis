"""File-integrity watchdog for approved folders (departments 10 and 15).

Captures a SHA-256 baseline of files under an approved folder and later
reports exactly what changed, appeared, or disappeared. Detection only:
JARVIS never quarantines or deletes anything on its own. Symlinks are not
followed, mirroring the approved-folder rules elsewhere.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import db
from security import utc_iso

SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", "dist", "build"}
MAX_FILES = 1000
MAX_FILE_BYTES = 10 * 1024 * 1024
CHUNK = 1024 * 64


class IntegrityError(Exception):
    pass


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


def scan_folder(base: Path, display_root: Path) -> dict[str, Any]:
    """Hash files under `base`. Caller must resolve `base` inside approved folders."""
    if not base.exists():
        raise IntegrityError("That path does not exist inside the approved folders.")
    root = base.resolve()
    display = display_root.resolve()
    files: list[Path] = []
    if root.is_file():
        files = [root]
    else:
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                children = sorted(current.iterdir(), key=lambda p: p.name.lower())
            except OSError as exc:
                raise IntegrityError(f"Could not read a folder during the scan ({exc.__class__.__name__}).") from exc
            for child in children:
                if child.is_symlink():
                    continue
                if child.is_dir():
                    if child.name not in SKIP_DIRS:
                        stack.append(child)
                elif child.is_file():
                    files.append(child)
                    if len(files) >= MAX_FILES:
                        break
            if len(files) >= MAX_FILES:
                break
    rows: list[dict[str, Any]] = []
    skipped_large = 0
    for path in files:
        try:
            real = path.resolve()
            real.relative_to(display)
            stat = real.stat()
        except (OSError, ValueError):
            continue
        if stat.st_size > MAX_FILE_BYTES:
            skipped_large += 1
            continue
        try:
            digest = _digest(real)
        except OSError:
            continue
        try:
            rel = str(real.relative_to(display)).replace("\\", "/")
        except ValueError:
            rel = real.name
        rows.append({
            "path": str(real), "rel_path": rel, "size": stat.st_size, "digest": digest,
            "modified_at": utc_iso(datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)),
        })
    return {"root": str(root), "rows": rows, "skipped_large": skipped_large,
            "scanned": len(rows), "truncated": len(files) >= MAX_FILES}


def compare(base: Path, display_root: Path) -> dict[str, Any]:
    scanned = scan_folder(base, display_root)
    current = {row["path"]: row for row in scanned["rows"]}
    prefix = str(base.resolve())
    baseline_rows = [
        row for row in db.list_file_snapshots()
        if row["path"] == prefix or row["path"].startswith(prefix.rstrip("/\\") + "/")
    ]
    baseline = {row["path"]: row for row in baseline_rows}
    added = [current[p] for p in sorted(set(current) - set(baseline))]
    deleted = [baseline[p] for p in sorted(set(baseline) - set(current))]
    modified = []
    unchanged = 0
    for path in sorted(set(current) & set(baseline)):
        if current[path]["digest"] != baseline[path]["digest"] or current[path]["size"] != baseline[path]["size"]:
            modified.append({"path": current[path]["rel_path"], "old_size": baseline[path]["size"],
                             "new_size": current[path]["size"], "old_digest": baseline[path]["digest"][:16],
                             "new_digest": current[path]["digest"][:16]})
        else:
            unchanged += 1
    return {
        "root": scanned["root"], "baseline_exists": bool(baseline), "baseline_files": len(baseline),
        "current_files": len(current), "unchanged": unchanged,
        "added": [{"path": r["rel_path"], "size": r["size"]} for r in added],
        "modified": modified,
        "deleted": [{"path": r["rel_path"], "size": r["size"]} for r in deleted],
        "skipped_large": scanned["skipped_large"], "truncated": scanned["truncated"],
        "changed": bool(added or modified or deleted),
    }


def capture_baseline(base: Path, display_root: Path) -> dict[str, Any]:
    scanned = scan_folder(base, display_root)
    stored = db.replace_file_snapshots_scope(str(base.resolve()), scanned["rows"])
    return {"root": scanned["root"], "files_baselined": stored,
            "skipped_large": scanned["skipped_large"], "truncated": scanned["truncated"],
            "captured_at": utc_iso()}
