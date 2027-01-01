"""Reverse-engineering readiness: RAE + REA (docs/REVERSE_ENGINEERING.md).

Two external, MIT-licensed tools JARVIS integrates — never vendors:

- **RAE** (``reverse-api-engineer``, kalil0321): turns a website Sir
  drives/logs into in his own browser into a typed API client. JARVIS
  uses its *output* (reviewed connector code), not the tool at runtime.
- **REA** (``rea-agents``, morluto/rea): an MCP server + CLI that answers
  questions about binaries/APKs/Electron/JS/network recordings with
  cited evidence. Registered in ``data/mcp_servers.json`` so the MCP
  bridge exposes it like any other server (read-only tools free,
  everything else approval-gated).

This module is the honest doctor: it reports what is actually present
on this machine, never pretends an install happened, and names the
exact next step. Installing happens only from Sir's own run of
``scripts/setup_os_control.py --install`` (``ensure_reverseeng``),
never silently from chat. Networks/tools are Sir's own accounts and
software only — see the responsible-use boundaries in the guide.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Any, Callable

RAE_PACKAGE = "reverse-api-engineer"
RAE_BIN = "reverse-api-engineer"
REA_PACKAGE = "rea-agents"
REA_VERSION = "7.1.0"  # pinned to REA's published mcp.json; bump deliberately
REA_MIN_NODE = "22.23.4 / 24.22.1 / 26.12.1+ (per REA engines)"

RAE_REPO = "https://github.com/kalil0321/reverse-api-engineer"
REA_REPO = "https://github.com/morluto/rea"

_PROVIDERS = {
    "ghidra": "analyzeHeadless",  # free (NSA) — optional deep-analysis provider
    "ida": "idat64",              # commercial — optional
    "hopper": "hopper",           # commercial — optional
    "jadx": "jadx",               # Android APK decompile — optional
}


def _which(name: str) -> str | None:
    return shutil.which(name)


def parse_version(text: str) -> tuple[int, int, int] | None:
    """Parse 'v22.23.4' / '22.23.4' style version strings."""
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def node_series_ok(version: tuple[int, int, int] | None) -> bool:
    """REA engines: ^22.23.4 || ^24.22.1 || >=26.12.1 — series-checked."""
    if version is None:
        return False
    major, minor, patch = version
    if major == 22:
        return (minor, patch) >= (23, 4)
    if major == 24:
        return (minor, patch) >= (22, 1)
    if major >= 26:
        return (minor, patch) >= (12, 1)
    return False


def _node_version(which: Callable[[str], str | None] = _which,
                  runner: Callable[..., Any] = subprocess.run) -> tuple[int, int, int] | None:
    node = which("node")
    if not node:
        return None
    try:
        proc = runner([node, "-v"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_version(proc.stdout or "")


def _rae_installed(which: Callable[[str], str | None]) -> tuple[bool, str]:
    path = which(RAE_BIN)
    if path:
        return True, path
    try:
        import importlib.metadata

        return True, f"pip package {importlib.metadata.version(RAE_PACKAGE)}"
    except Exception:  # noqa: BLE001 - not installed in this interpreter
        return False, ""


def rea_mcp_entry() -> dict[str, Any]:
    """The mcp_servers.json entry for REA (matches REA's published mcp.json)."""
    return {
        "name": "rea",
        "command": "npx",
        "args": ["-y", f"{REA_PACKAGE}@{REA_VERSION}", "mcp"],
        "_comment": ("REA reverse-engineering MCP (morluto/rea). Requires Node "
                     f"{REA_MIN_NODE}. Read-only tools run free via JARVIS's bridge; "
                     "long analyses may exceed the bridge timeout — use the REA CLI "
                     "through the gated shell instead (docs/REVERSE_ENGINEERING.md)."),
    }


def rae_status(which: Callable[[str], str | None] = _which) -> dict[str, Any]:
    installed, where = _rae_installed(which)
    uv = which("uv")
    if uv:
        install_cmd = "uv tool install reverse-api-engineer"
    else:
        install_cmd = "python -m pip install reverse-api-engineer"
    return {
        "tool": "RAE — reverse-api-engineer (website → typed API client)",
        "repo": RAE_REPO,
        "installed": installed,
        "path": where,
        "install_command": install_cmd,
        "manual_capture_hint": ("Manual browser mode also needs the optional extra: "
                                "pip install 'reverse-api-engineer[manual]' && "
                                "playwright install chromium"),
        "detail": ("Ready: run reverse-api-engineer on Sir's PC, drive/login the "
                   "site, review the generated client, then wire it in as a connector."
                   if installed else
                   "Not installed. --install fetches it automatically (uv tool / pip); "
                   "agent mode additionally needs a coding agent (Claude Code/Codex/…)."),
    }


def rea_status(which: Callable[[str], str | None] = _which,
               node_version: tuple[int, int, int] | None = None) -> dict[str, Any]:
    if node_version is None:
        node_version = _node_version(which)
    node_ok = node_series_ok(node_version)
    providers = {name: (which(binary) or "") for name, binary in _PROVIDERS.items()}
    return {
        "tool": "REA — rea-agents (evidence-based reverse engineering, MCP + CLI)",
        "repo": REA_REPO,
        "package": f"{REA_PACKAGE}@{REA_VERSION}",
        "node_found": node_version is not None,
        "node_version": ".".join(str(p) for p in node_version) if node_version else "",
        "node_supported": node_ok,
        "node_required": REA_MIN_NODE,
        "npx_found": bool(which("npx")),
        "providers": providers,
        "providers_note": ("Optional deep-analysis providers; none installed is fine "
                           "for JS/Electron/website/network evidence. Ghidra is the "
                           "free option for native binaries."),
        "mcp_entry": rea_mcp_entry(),
        "detail": ("Ready: add the rea entry to data/mcp_servers.json (the example "
                   "file already contains it); JARVIS exposes REA via mcp__rea__*."
                   if node_ok else
                   f"Node missing or too old for REA (needs {REA_MIN_NODE}; found "
                   f"{'.'.join(str(p) for p in node_version) if node_version else 'none'}). "
                   "Upgrade Node.js first — REA runs via npx, no global install needed."),
    }


def status(which: Callable[[str], str | None] = _which,
           node_version: tuple[int, int, int] | None = None) -> dict[str, Any]:
    """Full readiness report. Read-only; safe to call any time."""
    rae = rae_status(which)
    rea = rea_status(which, node_version=node_version)
    configured = bool(rae["installed"] or rea["node_supported"])
    steps: list[str] = []
    if not rae["installed"]:
        steps.append(f"RAE: {rae['install_command']} (or re-run "
                     "scripts/setup_os_control.py --install)")
    if not rea["node_supported"]:
        steps.append(f"REA: install/upgrade Node.js ({REA_MIN_NODE}) from nodejs.org, "
                     "then add the rea entry to data/mcp_servers.json")
    if rea["node_supported"] and not rea["npx_found"]:
        steps.append("REA: npx not found next to node — reinstall Node.js (ships npm/npx)")
    return {
        "rae": rae,
        "rea": rea,
        "configured": configured,
        "steps": steps,
        "guide": "docs/REVERSE_ENGINEERING.md",
        "rule": ("Readiness only — 'installed' means the binary/package exists on this "
                 "machine. JARVIS never claims a capture/analysis happened without evidence."),
    }


def install_plan(which: Callable[[str], str | None] = _which,
                 node_version: tuple[int, int, int] | None = None) -> list[dict[str, Any]]:
    """What --install would do, per component (dry-run/report use)."""
    st = status(which, node_version=node_version)
    return [
        {"component": "rae (reverse-api-engineer)",
         "present": st["rae"]["installed"],
         "action": "already installed" if st["rae"]["installed"] else st["rae"]["install_command"]},
        {"component": "rea (rea-agents via npx)",
         "present": st["rea"]["node_supported"],
         "action": ("warm the npx cache (npx -y rea-agents@%s --help)" % REA_VERSION
                    if st["rea"]["node_supported"] else
                    f"blocked: Node {st['rea']['node_required']} required first")},
        {"component": "rea MCP entry in data/mcp_servers.json",
         "present": st["rea"]["node_supported"],
         "action": "included in mcp_servers.example.json; scaffold copies it create-if-absent"},
    ]


def ensure_reverseeng(which: Callable[[str], str | None] = _which,
                      runner: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Install/warm what's missing. Only called from setup --install
    (Sir explicitly ran it). Failures are reported plainly, never hidden."""
    actions: list[str] = []
    failures: list[str] = []
    rae = rae_status(which)
    if rae["installed"]:
        actions.append(f"RAE already installed ({rae['path']})")
    else:
        cmd = (["uv", "tool", "install", RAE_PACKAGE] if which("uv")
               else ["python", "-m", "pip", "install", RAE_PACKAGE])
        try:
            proc = runner(cmd, capture_output=True, text=True, timeout=600)
            if proc.returncode == 0:
                actions.append(f"RAE installed: {' '.join(cmd)}")
            else:
                failures.append(f"RAE install failed (rc={proc.returncode}): "
                                f"{(proc.stderr or proc.stdout or '')[-300:]}")
        except (OSError, subprocess.SubprocessError) as exc:
            failures.append(f"RAE install failed ({exc.__class__.__name__}): {exc}")
    node_version = _node_version(which, runner)
    if node_series_ok(node_version):
        npx = which("npx")
        if npx:
            try:
                proc = runner([npx, "-y", f"{REA_PACKAGE}@{REA_VERSION}", "--help"],
                              capture_output=True, text=True, timeout=300)
                if proc.returncode == 0:
                    actions.append(f"REA npx cache warmed ({REA_PACKAGE}@{REA_VERSION})")
                else:
                    failures.append(f"REA warm-up failed (rc={proc.returncode}) — "
                                    "first real use will fetch it via npx instead")
            except (OSError, subprocess.SubprocessError) as exc:
                failures.append(f"REA warm-up failed ({exc.__class__.__name__})")
        else:
            failures.append("REA: npx not found next to Node — reinstall Node.js")
    else:
        found = ".".join(str(p) for p in node_version) if node_version else "none"
        actions.append(f"REA skipped: Node {REA_MIN_NODE} required (found {found})")
    return {"actions": actions, "failures": failures, "status": status(which)}
