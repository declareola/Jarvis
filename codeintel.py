"""Technical intelligence over codebases (department 06).

A read-only scan of a repository inside the approved folders: languages and
size, TODO/FIXME debt, Python structure and rough complexity hotspots,
largest files, and syntax errors. Symlinks out of the scanned root are never
followed and file content is never sent anywhere.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Any

from security import redact_sensitive, sensitive_content

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".tox", ".pytest_cache", ".mypy_cache"}
TEXT_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs",
    ".rb", ".php", ".swift", ".kt", ".scala", ".sh", ".ps1", ".html", ".css", ".scss", ".sql",
    ".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".xml",
}
MARKERS = ("TODO", "FIXME", "HACK", "XXX", "BUG")
MAX_FILES = 5000
MAX_BYTES_PER_FILE = 2_000_000


class CodeIntelError(Exception):
    pass


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _iter_files(base: Path):
    count = 0
    for current, dirs, files in base.walk() if hasattr(base, "walk") else _walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (Path(current) / d).is_symlink()]
        for name in sorted(files):
            path = Path(current) / name
            if path.is_symlink() or not _inside(path, base):
                continue
            yield path
            count += 1
            if count >= MAX_FILES:
                return


def _walk(base: Path):
    # Python 3.11 fallback shape: (dirpath, dirnames, filenames)
    stack = [base]
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        dirs = [p for p in children if p.is_dir() and not p.is_symlink()]
        files = [p.name for p in children if p.is_file()]
        yield str(current), [p.name for p in dirs], files
        stack.extend(reversed(dirs))


def _complexity_hint(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension)):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
    return score


def scan_codebase(base: Path) -> dict[str, Any]:
    if not base.is_dir():
        raise CodeIntelError("scan_codebase needs a folder inside the approved folders.")
    root = base.resolve()
    by_ext: dict[str, dict[str, int]] = {}
    total_files = 0
    total_bytes = 0
    total_lines = 0
    markers: list[dict[str, Any]] = []
    python_stats = {"files": 0, "functions": 0, "classes": 0, "imports": 0}
    hotspots: list[dict[str, Any]] = []
    syntax_errors: list[dict[str, Any]] = []
    largest: list[dict[str, Any]] = []

    for path in _iter_files(root):
        rel = str(path.resolve().relative_to(root))
        ext = path.suffix.lower() or "(no extension)"
        try:
            size = path.stat().st_size
        except OSError:
            continue
        total_files += 1
        total_bytes += size
        entry = by_ext.setdefault(ext, {"files": 0, "bytes": 0, "lines": 0})
        entry["files"] += 1; entry["bytes"] += size
        largest.append({"path": rel, "size": size})
        if ext not in TEXT_EXTENSIONS or size > MAX_BYTES_PER_FILE:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        entry["lines"] += len(lines)
        total_lines += len(lines)
        if sensitive_content(text[:5000]) or sensitive_content(text[-5000:]):
            # Do not mine content that looks sensitive beyond aggregate counts.
            if ext == ".py":
                python_stats["files"] += 1
            continue
        for lineno, line in enumerate(lines, 1):
            upper = line.upper()
            hit = next((m for m in MARKERS if m in upper), None)
            if hit and len(markers) < 200:
                markers.append({"path": rel, "line": lineno, "marker": hit, "text": redact_sensitive(line.strip())[:240]})
        if ext == ".py":
            python_stats["files"] += 1
            try:
                tree = ast.parse(text, filename=rel)
            except SyntaxError as exc:
                syntax_errors.append({"path": rel, "line": exc.lineno, "message": str(exc.msg)[:200]})
                continue
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    pass
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    python_stats["functions"] += 1
                    end = getattr(node, "end_lineno", node.lineno) or node.lineno
                    length = max(1, end - node.lineno + 1)
                    complexity = _complexity_hint(node)
                    if length > 80 or complexity > 10:
                        hotspots.append({"path": rel, "line": node.lineno, "name": node.name,
                                         "lines": length, "complexity_hint": complexity})
                elif isinstance(node, ast.ClassDef):
                    python_stats["classes"] += 1
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    python_stats["imports"] += 1
    largest.sort(key=lambda item: -item["size"])
    hotspots.sort(key=lambda item: (-(item["lines"] + item["complexity_hint"]), item["path"], item["line"]))
    marker_counts = Counter(m["marker"] for m in markers)
    return {
        "root": root.name, "files_scanned": total_files, "bytes": total_bytes, "lines": total_lines,
        "extensions": [ {"extension": ext, **data} for ext, data in sorted(by_ext.items(), key=lambda kv: -kv[1]["files"])[:30]],
        "markers": markers[:200], "marker_counts": dict(marker_counts),
        "python": python_stats, "hotspots": hotspots[:30],
        "syntax_errors": syntax_errors[:25], "largest_files": largest[:15],
        "note": "Complexity is a rough branch-count hint for review priority, not a certified metric.",
    }
