"""Reverse-engineering integration tests: RAE/REA readiness honesty,
Node series rules, REA MCP entry shape, ensure_* with fake runners,
connectivity surface, gating, example config, setup dry-run plan.

Hermetic: no installs, no network, no real node/rae binaries required.
"""

import importlib.metadata
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import connectivity
import db
import governance
import reverseeng
import tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def no_rae_package(jarvis_env, monkeypatch):
    def _missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    # RAE package is not expected in JARVIS's venv; make that deterministic.
    monkeypatch.setattr(importlib.metadata, "version", _missing)
    db.init_db()


def _none(name):
    return None


# ---- Node series rules (REA engines: ^22.23.4 || ^24.22.1 || >=26.12.1) ----

@pytest.mark.parametrize("text,expected", [
    ("v22.22.3", False), ("v22.23.4", True), ("v22.24.0", True),
    ("v23.11.0", False), ("v24.0.0", False), ("v24.22.1", True),
    ("v25.0.0", False), ("v26.12.0", False), ("v26.12.1", True),
    ("garbage", False), ("", False),
])
def test_node_series_rules(text, expected):
    assert reverseeng.node_series_ok(reverseeng.parse_version(text)) is expected


def test_parse_version_shapes():
    assert reverseeng.parse_version("v24.22.1") == (24, 22, 1)
    assert reverseeng.parse_version("node 22.23.4\n") == (22, 23, 4)
    assert reverseeng.parse_version("nope") is None


# ---- Status honesty ----

def test_status_nothing_installed_is_plain():
    st = reverseeng.status(which=_none, node_version=None)
    # rea_status computed node via _node_version(_none) -> None deterministic
    assert st["rae"]["installed"] is False
    assert st["rea"]["node_supported"] is False
    assert st["rea"]["node_found"] is False
    assert st["configured"] is False
    assert any("reverse-api-engineer" in s for s in st["steps"])
    assert any("Node" in s for s in st["steps"])
    assert st["guide"] == "docs/REVERSE_ENGINEERING.md"


def test_status_ready_when_rae_and_node_present():
    def which(name):
        return f"/fake/bin/{name}" if name in ("reverse-api-engineer", "uv", "npx") else None

    st = reverseeng.status(which=which, node_version=(24, 22, 1))
    assert st["rae"]["installed"] is True
    assert st["rea"]["node_supported"] is True
    assert st["configured"] is True
    assert st["steps"] == []
    assert st["rea"]["providers"]["ghidra"] == ""  # optional, absence is fine


def test_rea_mcp_entry_shape_matches_published_registry():
    entry = reverseeng.rea_mcp_entry()
    assert entry["name"] == "rea"
    assert entry["command"] == "npx"
    assert entry["args"] == ["-y", f"rea-agents@{reverseeng.REA_VERSION}", "mcp"]


def test_mcp_example_contains_rea_entry():
    example = json.loads(open(os.path.join(ROOT, "mcp_servers.example.json")).read())
    rea = [s for s in example["mcpServers"] if s["name"] == "rea"]
    assert len(rea) == 1
    assert rea[0]["command"] == "npx"
    assert any("rea-agents@" in a for a in rea[0]["args"])


# ---- ensure_reverseeng with fakes (never really installs) ----

def _fake_runner(calls, node_out="v24.22.1", rc=0):
    def run(cmd, capture_output=True, text=True, timeout=None):
        calls.append(list(cmd))
        stdout = node_out if cmd[-1] == "-v" else ""
        return SimpleNamespace(returncode=rc, stdout=stdout, stderr="boom" if rc else "")
    return run


def test_ensure_installs_rae_via_uv_and_warms_rea():
    calls = []

    def which(name):
        return {"uv": "/fake/uv", "node": "/fake/node", "npx": "/fake/npx"}.get(name)

    result = reverseeng.ensure_reverseeng(which=which, runner=_fake_runner(calls))
    assert result["failures"] == []
    flat = [" ".join(c) for c in calls]
    assert any(c.startswith("uv tool install reverse-api-engineer") for c in flat)
    assert any("rea-agents@" in c and "--help" in c for c in flat)


def test_ensure_falls_back_to_pip_and_reports_rae_failure():
    calls = []

    def which(name):
        return {"node": "/fake/node", "npx": "/fake/npx"}.get(name)

    result = reverseeng.ensure_reverseeng(which=which, runner=_fake_runner(calls, rc=3))
    flat = [" ".join(c) for c in calls]
    assert any("pip install reverse-api-engineer" in c for c in flat)
    assert any("RAE install failed" in f for f in result["failures"])
    assert any("REA warm-up failed" in f for f in result["failures"])


def test_ensure_skips_rea_on_old_node():
    calls = []

    def which(name):
        return {"node": "/fake/node", "npx": "/fake/npx",
                "reverse-api-engineer": "/fake/rae"}.get(name)

    result = reverseeng.ensure_reverseeng(
        which=which, runner=_fake_runner(calls, node_out="v22.22.3"))
    assert any("REA skipped" in a for a in result["actions"])
    assert not any("rea-agents@" in " ".join(c) and "--help" in c for c in calls)


# ---- Registry / surfaces / setup plan ----

def test_tool_and_governance_level():
    assert tools.TOOLS["reverse_engineering_status"]["approval"] is False
    assert governance.classify_tool("reverse_engineering_status", approval=False) == 1
    res = tools.execute_tool("reverse_engineering_status", {})
    assert res["ok"] is True
    assert "rae" in res["data"] and "rea" in res["data"]


def test_connectivity_surface_present():
    report = connectivity.connectivity_report()
    match = [s for s in report["surfaces"] if s["surface"] == "reverse_engineering"]
    assert len(match) == 1
    assert match[0]["state"] in ("configured", "not_configured")
    assert "RAE" in match[0]["detail"]


def test_install_plan_never_claims_what_is_absent():
    plan = reverseeng.install_plan(which=_none, node_version=None)
    by_component = {p["component"]: p for p in plan}
    assert by_component["rae (reverse-api-engineer)"]["present"] is False
    assert "blocked" in by_component["rea (rea-agents via npx)"]["action"]


def test_setup_dry_run_shows_reverse_engineering_plan():
    proc = subprocess.run([sys.executable, "scripts/setup_os_control.py", "--dry-run"],
                          capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    assert "reverse-engineering plan" in proc.stdout
    assert "Dry run" in proc.stdout
