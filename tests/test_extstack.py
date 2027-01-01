"""External stack tests: config/placeholder honesty, n8n + Postiz
connectors (stubbed HTTP seam), gating, doctor honesty (incl. the
hardware-required Xiaozhi), ensure_* with fake runners, MCP example
entries, connectivity surface, setup dry-run plan.

Hermetic: no network, no Docker, no real installs, no sidecars.
"""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import connectivity
import db
import extstack
import governance
import tools
from config import CONFIG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    for var in ("JARVIS_N8N_BASE_URL", "JARVIS_N8N_WEBHOOK_SECRET",
                "JARVIS_POSTIZ_BASE_URL", "JARVIS_POSTIZ_API_KEY",
                "JARVIS_MIXPOST_BASE_URL", "JARVIS_MIXPOST_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    db.init_db()


def _none(name):
    return None


def _stub_http(monkeypatch, handler):
    calls = []

    def fake(method, url, headers=None, body=None, timeout=20.0):
        calls.append({"method": method, "url": url, "headers": headers or {}, "body": body or ""})
        return handler(method, url, calls[-1])

    monkeypatch.setattr(connectivity, "http_request", fake)
    return calls


def _ok(body="{}"):
    return {"method": "POST", "url": "", "status": 200, "ok": True,
            "content_type": "application/json", "elapsed_ms": 1,
            "truncated": False, "body": body, "note": ""}


# ---- Config honesty ----

def test_unconfigured_by_default_and_placeholders_rejected():
    assert extstack.n8n_config()["base_url"] == ""
    assert extstack.postiz_config()["api_key"] == ""
    (CONFIG.data_dir / "postiz.json").write_text(json.dumps(
        {"base_url": "https://api.postiz.com/public/v1",
         "api_key": "PASTE_POSTIZ_API_KEY_HERE"}))
    assert extstack.postiz_config()["api_key"] == ""  # placeholder != configured
    (CONFIG.data_dir / "postiz.json").write_text(json.dumps(
        {"base_url": "http://localhost:4007/public/v1", "api_key": "real-key-123"}))
    cfg = extstack.postiz_config()
    assert cfg["api_key"] == "real-key-123" and cfg["base_url"].endswith("/public/v1")
    with pytest.raises(extstack.ExtStackError, match="not configured"):
        extstack.n8n_trigger("jarvis-notify", {})


def test_env_overrides_file(monkeypatch):
    (CONFIG.data_dir / "n8n.json").write_text(json.dumps({"base_url": "http://file-host:5678"}))
    monkeypatch.setenv("JARVIS_N8N_BASE_URL", "http://env-host:5678/")
    assert extstack.n8n_config()["base_url"] == "http://env-host:5678"


# ---- n8n connector ----

def test_n8n_trigger_stubbed(monkeypatch):
    monkeypatch.setenv("JARVIS_N8N_BASE_URL", "http://localhost:5678")
    monkeypatch.setenv("JARVIS_N8N_WEBHOOK_SECRET", "s3cr3t-value")
    calls = _stub_http(monkeypatch, lambda m, u, c: _ok('{"received":true}'))
    out = extstack.n8n_trigger("jarvis-notify", {"task": "morning brief"})
    assert out["ok"] is True and out["workflow"] == "jarvis-notify"
    call = calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "http://localhost:5678/webhook/jarvis-notify"
    assert call["headers"]["X-Jarvis-Secret"] == "s3cr3t-value"
    assert json.loads(call["body"]) == {"task": "morning brief"}
    assert "s3cr3t-value" not in json.dumps(out)  # secret never echoed back


# ---- Postiz connector ----

def test_postiz_integrations_and_publish_stubbed(monkeypatch):
    (CONFIG.data_dir / "postiz.json").write_text(json.dumps(
        {"base_url": "http://localhost:4007/public/v1", "api_key": "KEY-abc"}))

    def handler(method, url, call):
        assert call["headers"]["Authorization"] == "KEY-abc"
        if url.endswith("/integrations"):
            return _ok(json.dumps([{"id": "int1", "name": "Sir on X", "provider": "x"},
                                   {"id": "int2", "name": "ITECH LinkedIn", "provider": "linkedin"}]))
        if url.endswith("/posts"):
            return _ok('{"id":"post99"}')
        raise AssertionError(url)

    _stub_http(monkeypatch, handler)
    listed = tools.execute_tool("postiz_integrations", {})
    assert listed["ok"] is True and listed["data"]["count"] == 2
    assert listed["data"]["channels"][0]["provider"] == "x"
    assert "KEY-abc" not in json.dumps(listed)

    published = tools.execute_tool(
        "postiz_publish",
        {"integration_id": "int1", "content": "Hello world",
         "settings_type": "x", "settings": {"who_can_reply_post": "everyone"}},
        approved=True)
    assert published["ok"] is True
    body = json.dumps(published)
    assert "KEY-abc" not in body


def test_postiz_publish_payload_shape(monkeypatch):
    monkeypatch.setenv("JARVIS_POSTIZ_API_KEY", "KEY-xyz")
    seen = {}

    def handler(method, url, call):
        seen["url"] = url
        seen["payload"] = json.loads(call["body"])
        return _ok('{"id":"p1"}')

    _stub_http(monkeypatch, handler)
    out = extstack.postiz_publish("int9", "Launch day", settings_type="linkedin",
                                  images=["https://example.com/a.jpg"])
    payload = seen["payload"]
    assert seen["url"].endswith("/public/v1/posts")
    assert payload["type"] == "now" and payload["shortLink"] is False
    post = payload["posts"][0]
    assert post["integration"]["id"] == "int9"
    assert post["value"][0]["content"] == "Launch day"
    assert post["value"][0]["image"] == ["https://example.com/a.jpg"]
    assert post["settings"]["__type"] == "linkedin"
    assert out["integration_id"] == "int9"
    with pytest.raises(extstack.ExtStackError, match="non-empty"):
        extstack.postiz_publish("int9", "  ")
    with pytest.raises(extstack.ExtStackError, match="ISO date"):
        extstack.postiz_publish("int9", "hi", when="schedule")


# ---- Gating ----

def test_gating_matrix():
    for name in ("external_stack_status", "postiz_integrations"):
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in ("n8n_trigger", "postiz_publish"):
        assert tools.TOOLS[name]["approval"] is True, name
        assert governance.classify_tool(name, approval=True) == 3, name
    res = tools.execute_tool("postiz_publish", {"integration_id": "i", "content": "x"})
    assert res["ok"] is False and res.get("approval_required") is True
    secret = tools.execute_tool("n8n_trigger",
                                {"path": "w", "payload": {"password": "hunter2"}},
                                approved=True)
    assert secret["ok"] is False  # secret-screened before any send


def test_tools_fail_plainly_when_unconfigured():
    res = tools.execute_tool("postiz_integrations", {})
    assert res["ok"] is False and "data/postiz.json" in res["error"]
    res = tools.execute_tool("n8n_trigger", {"path": "w"}, approved=True)
    assert res["ok"] is False and "data/n8n.json" in res["error"]


# ---- Doctor honesty ----

def test_doctor_honesty(tmp_path):
    st = extstack.status(which=_none, root=tmp_path, ha_configured=False)
    items = st["items"]
    assert items["xiaozhi_esp32"]["state"] == "hardware_required"
    assert items["n8n"]["state"] == "not_configured"
    assert items["postiz"]["state"] == "not_configured"
    assert items["open_computer_use"]["state"] == "not_configured"
    assert items["home_assistant"]["state"] == "not_configured"
    assert st["total"] == 12
    assert all(step for step in st["steps"])


def test_doctor_ready_paths(tmp_path):
    def which(name):
        return f"/fake/{name}" if name in ("npx", "adb", "uvx", "docker") else None

    st = extstack.status(which=which, root=tmp_path, ha_configured=True)
    assert st["items"]["playwright_mcp"]["state"] == "configured"
    assert st["items"]["mobile_mcp"]["state"] == "configured"
    assert st["items"]["ha_mcp"]["state"] == "configured"
    assert st["items"]["home_assistant"]["state"] == "configured"
    assert st["configured"] is True


# ---- ensure_extstack (fake runners; never really installs) ----

def _fake_runner(calls, rc=0):
    def run(cmd, capture_output=True, text=True, timeout=None):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=rc, stdout="", stderr="nope" if rc else "")
    return run


def test_ensure_warms_mcp_caches_and_pulls_n8n():
    calls = []

    def which(name):
        return {"npx": "/fake/npx", "uvx": "/fake/uvx", "docker": "/fake/docker",
                "git": "/fake/git", "node": "/fake/node"}.get(name)

    result = extstack.ensure_extstack(which=which, runner=_fake_runner(calls),
                                      root=ROOT)
    flat = [" ".join(c) for c in calls]
    assert any("@playwright/mcp@latest" in c for c in flat)
    assert any("@mobilenext/mobile-mcp@latest" in c for c in flat)
    assert any(c.startswith("/fake/docker pull n8nio/n8n") for c in flat)
    assert any("ha-mcp" in a for a in result["actions"])
    assert result["failures"] == []


def test_ensure_builds_open_computer_use_only_with_toolchain(tmp_path):
    calls = []

    def full_which(name):
        return {"git": "/fake/git", "node": "/fake/node", "pnpm": "/fake/pnpm",
                "cargo": "/fake/cargo"}.get(name)

    result = extstack.ensure_extstack(which=full_which, runner=_fake_runner(calls),
                                      root=tmp_path)
    flat = [" ".join(c) for c in calls]
    assert any("clone" in c and "open-computer-use" in c for c in flat)
    assert any("pnpm" in c and "install" in c for c in flat)
    assert any("build:native" in c for c in flat)

    calls2 = []
    skipped = extstack.ensure_extstack(which=lambda n: {"git": "/fake/git"}.get(n),
                                       runner=_fake_runner(calls2), root=tmp_path)
    assert any("open-computer-use skipped" in a for a in skipped["actions"])
    assert not any("clone" in " ".join(c) for c in calls2)


# ---- Registry / surfaces / example / setup ----

def test_mcp_example_entries_present():
    example = json.loads(open(os.path.join(ROOT, "mcp_servers.example.json")).read())
    by_name = {s["name"]: s for s in example["mcpServers"]}
    assert by_name["mobile-mcp"]["args"][-1].startswith("@mobilenext/mobile-mcp")
    assert by_name["ha-mcp"]["command"] == "uvx"
    assert "HOMEASSISTANT_TOKEN" in by_name["ha-mcp"]["env"]
    assert "open-computer-use" in by_name["computer-use"]["args"][0]
    assert by_name["playwright"]["command"] == "npx"  # pre-existing entry intact


def test_connectivity_surface_and_scaffold_templates():
    report = connectivity.connectivity_report()
    match = [s for s in report["surfaces"] if s["surface"] == "external_stack"]
    assert len(match) == 1 and "/12 ready" in match[0]["detail"]
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "setup_os", os.path.join(ROOT, "scripts", "setup_os_control.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("n8n.json", "postiz.json", "mixpost.json"):
        assert name in module.TEMPLATES
        assert module.TEMPLATES[name]["_instructions"]


def test_setup_dry_run_shows_external_stack_plan():
    proc = subprocess.run([sys.executable, "scripts/setup_os_control.py", "--dry-run"],
                          capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    assert "external-stack plan" in proc.stdout
    assert "n8n" in proc.stdout
