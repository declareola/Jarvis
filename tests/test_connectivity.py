"""External-connectivity tests: HTTP connector guards + stubbed transport,
MQTT publish against a fake in-process broker (real protocol bytes),
Home Assistant file-config fallback, inbound webhook auth, and the
unified connectivity report (including a no-secret-leak assertion).

Hermetic: no network, no broker, no devices. Everything runs against
tmp data dirs (jarvis_env) and stubbed transports.
"""

import io
import json
import os
import socket
import sys
import threading
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import connectivity
import db
import governance
import home
import tools
from config import CONFIG


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    for var in ("JARVIS_MQTT_HOST", "JARVIS_MQTT_PORT", "JARVIS_MQTT_USERNAME",
                "JARVIS_MQTT_PASSWORD", "JARVIS_HOMEASSISTANT_URL",
                "JARVIS_HOMEASSISTANT_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(CONFIG, "homeassistant_url", "")
    monkeypatch.setattr(CONFIG, "homeassistant_token", "")
    db.init_db()


# ---- Generic HTTP connector ----

def test_http_guards():
    with pytest.raises(connectivity.ConnectivityError):
        connectivity.http_request("GET", "ftp://example.com/x")
    with pytest.raises(connectivity.ConnectivityError, match="embedded credentials"):
        connectivity.http_request("GET", "https://user:pass@example.com/x")
    with pytest.raises(connectivity.ConnectivityError, match="metadata"):
        connectivity.http_request("GET", "http://169.254.169.254/latest/meta-data/")
    with pytest.raises(connectivity.ConnectivityError, match="metadata"):
        connectivity.http_request("GET", "http://metadata.google.internal/computeMetadata/v1/")
    with pytest.raises(connectivity.ConnectivityError):
        connectivity.http_request("GET", "https://example.com", body="no-get-body")
    with pytest.raises(connectivity.ConnectivityError):
        connectivity.http_request("FETCH", "https://example.com")


class _FakeResp:
    def __init__(self, status=200, body=b"hello", content_type="text/plain"):
        self.status = status
        self._body = body
        self.headers = self
        self._ct = content_type

    def get_content_type(self):
        return self._ct

    def read(self, n=-1):
        return self._body[:n] if n and n > 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_http_stubbed_success_and_error_as_data(monkeypatch):
    monkeypatch.setattr(connectivity.urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResp(200, b'{"on":true}'))
    out = connectivity.http_request("GET", "http://192.168.1.50/api/status")
    assert out["ok"] is True and out["status"] == 200 and '"on":true' in out["body"]

    def raise404(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {},
                                     io.BytesIO(b"no such device"))

    monkeypatch.setattr(connectivity.urllib.request, "urlopen", raise404)
    out = connectivity.http_request("POST", "http://192.168.1.50/api/cmd", body="{}")
    assert out["ok"] is False and out["status"] == 404 and "no such device" in out["body"]

    def raise_url(req, timeout=None):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(connectivity.urllib.request, "urlopen", raise_url)
    with pytest.raises(connectivity.ConnectivityError, match="Could not reach"):
        connectivity.http_request("GET", "http://192.168.1.99/x")


def test_http_request_tool_is_gated():
    res = tools.execute_tool("http_request", {"url": "http://192.168.1.50/api"})
    assert res["ok"] is False and res.get("approval_required") is True
    assert tools.TOOLS["http_request"]["approval"] is True
    assert tools.TOOLS["mqtt_publish"]["approval"] is True


# ---- MQTT against a fake broker (real wire protocol) ----

def _read_packet(conn):
    first = conn.recv(1)
    if not first:
        return None, b""
    multiplier, length = 1, 0
    while True:
        digit = conn.recv(1)[0]
        length += (digit & 0x7F) * multiplier
        multiplier *= 128
        if not digit & 0x80:
            break
    body = b""
    while len(body) < length:
        chunk = conn.recv(length - len(body))
        if not chunk:
            break
        body += chunk
    return first[0], body


def _start_broker(connack_rc=0):
    captured = {}

    def serve_once():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            captured["port"] = srv.getsockname()[1]
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(5)
                ptype, _body = _read_packet(conn)
                captured["connect_type"] = ptype
                conn.sendall(bytes([0x20, 0x02, 0x00, connack_rc]))
                while True:
                    ptype, body = _read_packet(conn)
                    if ptype is None:
                        break
                    if ptype & 0xF0 == 0x30:
                        tlen = int.from_bytes(body[:2], "big")
                        captured["topic"] = body[2:2 + tlen].decode()
                        captured["payload"] = body[2 + tlen:].decode()
                        captured["retain"] = bool(ptype & 0x01)
                    if ptype & 0xF0 == 0xE0:
                        break

    thread = threading.Thread(target=serve_once, daemon=True)
    thread.start()
    while "port" not in captured:
        threading.Event()._wait(0.01) if False else __import__("time").sleep(0.01)
    return captured, thread


def test_mqtt_publish_roundtrip(monkeypatch):
    captured, thread = _start_broker(connack_rc=0)
    monkeypatch.setenv("JARVIS_MQTT_HOST", "127.0.0.1")
    monkeypatch.setenv("JARVIS_MQTT_PORT", str(captured["port"]))
    out = connectivity.mqtt_publish("home/kitchen/light", "on", retain=True)
    thread.join(timeout=5)
    assert out["topic"] == "home/kitchen/light" and out["broker"].startswith("127.0.0.1:")
    assert captured["connect_type"] == 0x10
    assert captured["topic"] == "home/kitchen/light"
    assert captured["payload"] == "on"
    assert captured["retain"] is True


def test_mqtt_refused_and_validation(monkeypatch):
    captured, thread = _start_broker(connack_rc=4)
    monkeypatch.setenv("JARVIS_MQTT_HOST", "127.0.0.1")
    monkeypatch.setenv("JARVIS_MQTT_PORT", str(captured["port"]))
    with pytest.raises(connectivity.ConnectivityError, match="bad username/password"):
        connectivity.mqtt_publish("home/x", "1")
    thread.join(timeout=5)
    with pytest.raises(connectivity.ConnectivityError, match="wildcards"):
        connectivity.mqtt_publish("home/#", "1")
    status = connectivity.mqtt_status()
    assert status["configured"] is True and status["port"] == captured["port"]


def test_mqtt_unconfigured_plain(monkeypatch):
    monkeypatch.delenv("JARVIS_MQTT_HOST", raising=False)
    status = connectivity.mqtt_status()
    assert status["configured"] is False and "Mosquitto" in status["detail"]
    with pytest.raises(connectivity.ConnectivityError, match="No MQTT broker"):
        connectivity.mqtt_publish("home/x", "1")


# ---- Home Assistant: file config + single-entity tool ----

def test_home_assistant_file_config_fallback():
    cfg = {"url": "http://127.0.0.1:9", "token": "test-token"}
    (CONFIG.data_dir / "homeassistant.json").write_text(json.dumps(cfg))
    st = home.status()  # closed port 9: refuses fast, but configured must be True
    assert st["configured"] is True
    assert st["reachable"] is False


def test_get_home_entity_tool_plain_when_unconfigured():
    assert tools.TOOLS["get_home_entity"]["approval"] is False
    res = tools.execute_tool("get_home_entity", {"entity_id": "light.kitchen"})
    assert res["ok"] is False and "Home Assistant" in res["error"]


# ---- Inbound webhooks ----

def _write_hooks():
    (CONFIG.data_dir / "hooks.json").write_text(json.dumps(
        {"doorbell": {"token": "s3cret-door", "description": "Front door button"}}))


def test_hook_record_and_list_hides_tokens():
    _write_hooks()
    listing = connectivity.hook_list()
    assert listing["count"] == 1 and listing["hooks"][0]["name"] == "doorbell"
    assert "s3cret-door" not in json.dumps(listing)
    with pytest.raises(connectivity.ConnectivityError):
        connectivity.record_hook("doorbell", "wrong", "ding")
    with pytest.raises(connectivity.ConnectivityError):
        connectivity.record_hook("unknown-hook", "s3cret-door", "ding")
    out = connectivity.record_hook("doorbell", "s3cret-door", "ding-dong")
    assert out["recorded"] is True
    notes = db.list_notifications(limit=10)
    assert any("doorbell" in n["message"] for n in notes)


def test_hook_endpoint_over_http():
    from fastapi.testclient import TestClient

    import main as main_module

    _write_hooks()
    client = TestClient(main_module.create_app())
    ok = client.post("/api/hooks/doorbell", headers={"X-Hook-Token": "s3cret-door"},
                     content=b"ding")
    assert ok.status_code == 200 and ok.json()["recorded"] is True
    bad = client.post("/api/hooks/doorbell", headers={"X-Hook-Token": "nope"},
                      content=b"ding")
    assert bad.status_code == 403


# ---- Unified report ----

def test_connectivity_report_shape_and_no_secret_leak(monkeypatch):
    # mcp_servers is a computed property (env JSON wins) — drive it for real.
    monkeypatch.setenv("JARVIS_MCP_SERVERS", json.dumps(
        [{"name": "demo", "command": "x",
          "env": {"SECRET_TOKEN": "zzz-secret-value"}}]))
    report = connectivity.connectivity_report()
    names = {s["surface"] for s in report["surfaces"]}
    assert {"home_assistant", "google_apps", "microsoft_apps", "android_phone",
            "paired_node", "mqtt_iot", "mcp_servers", "browser_automation",
            "webhooks_inbound"} <= names
    assert all(s["state"] in ("connected", "configured", "not_configured", "unknown")
               for s in report["surfaces"])
    dumped = json.dumps(report)
    assert "zzz-secret-value" not in dumped
    mcp = next(s for s in report["surfaces"] if s["surface"] == "mcp_servers")
    assert mcp["servers"] == ["demo"] and mcp["state"] == "configured"
    via_tool = tools.execute_tool("connectivity_report", {})
    assert via_tool["ok"] is True


def test_connectivity_gating_matrix():
    for name in ("connectivity_report", "mqtt_status", "hook_list"):
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in ("http_request", "mqtt_publish"):
        assert tools.TOOLS[name]["approval"] is True, name
        assert governance.classify_tool(name, approval=True) == 3, name


def test_connectivity_endpoints_wired():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    assert client.get("/api/connectivity/report").status_code in (200, 401)
