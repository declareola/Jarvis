"""OS-level control tests: capability honesty, tool gating matrix,
node-agent token auth + round-trip, secret screening, emergency-stop
refusal, endpoints, and the setup script's dry run.

Hermetic: no display, no adb binary and no paired node are assumed — the
suite asserts the *honest* behaviour for whatever this machine actually
has, computed dynamically rather than hard-coding the sandbox.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
import governance
import oscontrol
import tools


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    monkeypatch.delenv("JARVIS_NODE_URL", raising=False)
    monkeypatch.delenv("JARVIS_NODE_TOKEN", raising=False)
    db.init_db()


READ_TOOLS = ("os_capabilities", "os_system_info", "os_list_processes",
              "os_window_list", "phone_status", "phone_info", "node_status")
ACTION_TOOLS = ("os_launch_app", "os_focus_window", "os_type_text",
                "os_press_keys", "os_click", "os_screenshot", "os_open_url",
                "phone_shell", "phone_tap", "phone_swipe", "phone_keyevent",
                "phone_launch_app", "phone_screenshot", "node_run")


def _has(module):
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


# ---- Capability honesty ----

def test_capabilities_shape_and_truthfulness():
    caps = oscontrol.capabilities()
    for key in ("platform", "local", "phone_adb", "node", "verdicts"):
        assert key in caps
    assert caps["local"]["processes"]["available"] == _has("psutil")
    assert caps["local"]["imaging"]["available"] == _has("PIL")
    assert caps["phone_adb"]["available"] == (shutil.which("adb") is not None)
    if not caps["phone_adb"]["available"]:
        assert "platform-tools" in caps["phone_adb"]["detail"]
    assert caps["node"]["configured"] is False  # env cleared by fixture
    assert len(caps["verdicts"]) == 4


def test_system_info_and_processes_work_with_psutil():
    if not _has("psutil"):
        pytest.skip("psutil not on this machine")
    info = tools.execute_tool("os_system_info", {})
    assert info["ok"] is True
    assert info["data"]["memory"]["total_bytes"] > 0
    res = tools.execute_tool("os_list_processes", {"limit": 5})
    assert res["ok"] is True
    assert 1 <= len(res["data"]["processes"]) <= 5
    assert all("pid" in p and "name" in p for p in res["data"]["processes"])


def test_gui_actions_fail_plainly_without_capability():
    if _has("pyautogui") and oscontrol._display_present():
        pytest.skip("GUI stack present on this machine — absence paths untestable here")
    for name, args in (("os_screenshot", {}),
                       ("os_window_list", {}),
                       ("os_click", {"x": 1, "y": 1})):
        res = tools.execute_tool(name, args, approved=True)
        assert res["ok"] is False, name
        assert res["error"], name  # plain reason, never a crash or invention


def test_phone_status_reports_absence_honestly():
    res = tools.execute_tool("phone_status", {})
    assert res["ok"] is True  # a status report succeeds by reporting
    data = res["data"]
    assert data["adb_available"] == (shutil.which("adb") is not None)
    if not data["adb_available"]:
        assert data["ready"] is False and "platform-tools" in data["detail"]


def test_phone_shell_without_adb_or_device_fails_plainly():
    res = tools.execute_tool("phone_shell", {"command": "getprop ro.product.model"},
                             approved=True)
    if shutil.which("adb") is None:
        assert res["ok"] is False and "adb not found" in res["error"]
    else:
        # adb exists: either it worked or it plainly explains pairing state.
        assert res["ok"] is True or "device" in res["error"] or "adb" in res["error"]


def test_node_status_unconfigured_is_plain():
    res = tools.execute_tool("node_status", {})
    assert res["ok"] is True
    assert res["data"]["configured"] is False
    assert "node_agent.py" in res["data"]["detail"]


# ---- Gating matrix ----

def test_reads_are_free_L1_actions_are_approval_gated_L3():
    for name in READ_TOOLS:
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in ACTION_TOOLS:
        assert tools.TOOLS[name]["approval"] is True, name
        assert governance.classify_tool(name, approval=True) == 3, name


def test_node_run_queues_approval_never_executes_silently():
    res = tools.execute_tool("node_run", {"action": "system_info", "params": {}})
    assert res["ok"] is False and res.get("approval_required") is True


def test_secret_text_is_screened_before_os_type():
    res = tools.execute_tool("os_type_text", {"text": "the password is hunter2"},
                             approved=True)
    assert res["ok"] is False
    assert "sensitive" in res["error"].lower() or "Refused" in res["error"]


def test_emergency_stop_refuses_os_actions():
    import safety

    safety.set_mode("emergency_stop", "os-control test")
    try:
        res = tools.execute_tool("os_click", {"x": 10, "y": 10}, approved=True)
        assert res["ok"] is False
        assert "emergency stop" in res["error"].lower()
        # Reads stay available for monitoring during the stop.
        read = tools.execute_tool("os_capabilities", {})
        assert read["ok"] is True
    finally:
        safety.set_mode("normal", "os-control test restore")


# ---- Node agent: token auth + real round-trip ----

def _http(method, url, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("X-Jarvis-Token", token)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode() or "{}")


def test_node_agent_auth_and_roundtrip():
    import node_agent

    server = node_agent.serve("127.0.0.1", 0, "test-token-123")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        code, _ = _http("GET", base + "/status")
        assert code == 401  # no token, no entry
        code, report = _http("GET", base + "/status", token="test-token-123")
        assert code == 200 and report["node"] == "jarvis-node-agent"
        assert "system_info" in report["actions"]
        code, info = _http("POST", base + "/action", token="test-token-123",
                           body={"action": "system_info", "params": {}})
        assert code == 200 and "platform" in info
        code, err = _http("POST", base + "/action", token="test-token-123",
                          body={"action": "rm_rf_everything", "params": {}})
        assert code == 400 and "unknown action" in err["error"]
        # JARVIS-side client against the same agent via env pairing.
        os.environ["JARVIS_NODE_URL"] = base
        os.environ["JARVIS_NODE_TOKEN"] = "test-token-123"
        try:
            status = oscontrol.node_status()
            assert status["configured"] is True and status["reachable"] is True
            ran = oscontrol.node_run("system_info", {})
            assert "platform" in ran
        finally:
            os.environ.pop("JARVIS_NODE_URL", None)
            os.environ.pop("JARVIS_NODE_TOKEN", None)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_node_run_rejects_unknown_action_client_side():
    with pytest.raises(oscontrol.OSControlError, match="Unknown node action"):
        oscontrol.node_run("delete_everything", {})


# ---- Endpoints + installer ----

def test_os_endpoints_wired():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    for path in ("/api/os/capabilities", "/api/phone/status", "/api/node/status"):
        resp = client.get(path)
        assert resp.status_code in (200, 401), path


def test_setup_script_dry_run():
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "scripts", "setup_os_control.py")
    proc = subprocess.run([sys.executable, script, "--dry-run"],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "pip install" in proc.stdout
    assert "adb" in proc.stdout
    assert "Dry run" in proc.stdout


def test_no_os_action_tool_is_ungated():
    """Belt and braces: scan the whole registry — anything that can drive a
    machine or phone must require approval, present or future."""
    drivers = ("os_launch", "os_focus", "os_type", "os_press", "os_click",
               "os_screenshot", "os_open", "phone_shell", "phone_tap",
               "phone_swipe", "phone_keyevent", "phone_launch",
               "phone_screenshot", "node_run")
    for name, spec in tools.TOOLS.items():
        if any(name.startswith(p) for p in drivers):
            assert spec["approval"] is True, name
