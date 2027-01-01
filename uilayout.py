"""Sir-arranged interface layout (docs/PERSISTENCE.md): JARVIS must not
overwhelm Sir with tabs, and must rearrange its own UI at his request.

The layout — tab order, hidden tabs, focus mode — is stored
server-side in ``data/ui_layout.json`` so it survives refresh,
logout and device switches. Sir rearranges by asking JARVIS in chat
(``ui_layout_set`` tool) or with the Settings presets; the frontend
applies it on load and re-checks periodically, so a chat-driven
rearrangement appears without a manual refresh dance.

Safety rails: unknown view names are rejected, at least 'chat' +
'settings' and two tabs total must stay visible (Sir can always get
back to chat and undo), and reset restores the factory order.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from security import utc_iso

VIEWS = ("omega", "chat", "briefing", "mission", "wealth", "memory",
         "projects", "reminders", "email", "files", "approvals", "log",
         "settings")
LABELS = {
    "omega": "Executive Dashboard", "chat": "Chat", "briefing": "Briefing",
    "mission": "Mission Control", "wealth": "Wealth 2027", "memory": "Memory",
    "projects": "Projects", "reminders": "Reminders", "email": "Email",
    "files": "Files", "approvals": "Approvals", "log": "Action log",
    "settings": "Settings",
}
ALWAYS_VISIBLE = ("chat", "settings")


class UILayoutError(Exception):
    pass


def _path() -> Path:
    from config import CONFIG

    return Path(CONFIG.data_dir) / "ui_layout.json"


def default_layout() -> dict[str, Any]:
    return {"tab_order": list(VIEWS), "hidden_tabs": [], "focus_mode": False,
            "updated_at": "", "is_default": True}


def _validated(order: Any, hidden: Any) -> tuple[list[str], list[str]]:
    clean_order: list[str] = []
    for name in order or []:
        if name not in VIEWS:
            raise UILayoutError(f"Unknown tab '{name}'. Views: {', '.join(VIEWS)}.")
        if name not in clean_order:
            clean_order.append(name)
    for name in VIEWS:  # any tab Sir didn't mention keeps a sane place at the end
        if name not in clean_order:
            clean_order.append(name)
    clean_hidden: list[str] = []
    for name in hidden or []:
        if name not in VIEWS:
            raise UILayoutError(f"Unknown tab '{name}'. Views: {', '.join(VIEWS)}.")
        if name not in clean_hidden:
            clean_hidden.append(name)
    for required in ALWAYS_VISIBLE:
        if required in clean_hidden:
            raise UILayoutError(
                f"'{required}' must stay visible so Sir can always reach chat/settings and undo.")
    if len(VIEWS) - len(clean_hidden) < 2:
        raise UILayoutError("At least two tabs must stay visible.")
    return clean_order, clean_hidden


def get_layout() -> dict[str, Any]:
    path = _path()
    if not path.exists():
        return default_layout()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_layout()
    try:
        order, hidden = _validated(stored.get("tab_order"), stored.get("hidden_tabs"))
    except UILayoutError:
        return default_layout()
    return {"tab_order": order, "hidden_tabs": hidden,
            "focus_mode": bool(stored.get("focus_mode")),
            "updated_at": stored.get("updated_at", ""), "is_default": False}


def set_layout(tab_order: Any = None, hidden_tabs: Any = None,
               focus_mode: Any = None) -> dict[str, Any]:
    current = get_layout()
    order, hidden = _validated(
        tab_order if tab_order is not None else current["tab_order"],
        hidden_tabs if hidden_tabs is not None else current["hidden_tabs"])
    payload = {
        "tab_order": order,
        "hidden_tabs": hidden,
        "focus_mode": current["focus_mode"] if focus_mode is None else bool(focus_mode),
        "updated_at": utc_iso(),
    }
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return {**payload, "is_default": False,
            "visible_tabs": [v for v in order if v not in hidden],
            "note": ("Saved on the server — applies on every refresh/device and is "
                     "picked up live by open dashboards within ~30 seconds.")}


def reset_layout() -> dict[str, Any]:
    path = _path()
    if path.exists():
        path.unlink()
    return {**default_layout(),
            "note": "Factory layout restored (all 13 tabs, default order)."}


def presets() -> dict[str, Any]:
    """Named arrangements Sir (or JARVIS, on request) can apply in one call."""
    return {
        "default": {"tab_order": list(VIEWS), "hidden_tabs": [], "focus_mode": False},
        "focus": {"tab_order": ["omega", "chat", "mission", "approvals", "settings",
                                *[v for v in VIEWS if v not in
                                  ("omega", "chat", "mission", "approvals", "settings")]],
                  "hidden_tabs": [], "focus_mode": True},
        "minimal": {"tab_order": list(VIEWS),
                    "hidden_tabs": ["briefing", "projects", "reminders", "files", "log"],
                    "focus_mode": True},
    }
