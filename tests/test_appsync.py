"""Connected-apps + automatic-setup tests.

Hermetic: no network, no credentials, no phone. The OAuth/API HTTP seam
(``appsync._http_json``) and the platform-tools downloader are stubbed;
everything else runs for real — state detection, token refresh + file
permissions, URL/PKCE construction, tool gating, secret screening,
phone_doctor shape, and the connect/setup scripts' dry runs.
"""

import io
import json
import os
import stat
import subprocess
import sys
import urllib.parse
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import appsync
import db
import governance
import oscontrol
import tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    for var in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                "MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_SECRET",
                "JARVIS_NODE_URL", "JARVIS_NODE_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    db.init_db()


def _authorise(provider="google", monkeypatch=None, expires_in=7200):
    if monkeypatch is not None:
        monkeypatch.setenv(f"{provider.upper()}_CLIENT_ID", "test-client-id")
        monkeypatch.setenv(f"{provider.upper()}_CLIENT_SECRET", "test-secret")
    return appsync.save_token(provider, {"access_token": "acc-123",
                                         "refresh_token": "ref-456",
                                         "expires_in": expires_in})


# ---- State detection (no credentials configured) ----

def test_google_and_microsoft_status_unconfigured():
    g = appsync.google_status()
    assert g["provider"] == "google" and g["client_configured"] is False
    assert g["authorised"] is False
    assert any("connect_google.py" in s for s in g["steps"])
    m = appsync.microsoft_status()
    assert m["provider"] == "microsoft" and m["client_configured"] is False
    assert any("connect_microsoft.py" in s for s in m["steps"])


def test_tools_report_unconfigured_plainly():
    res = tools.execute_tool("gmail_search", {"q": "invoice"})
    assert res["ok"] is False and "connect_google.py" in res["error"]
    res = tools.execute_tool("outlook_list", {})
    assert res["ok"] is False and "connect_microsoft.py" in res["error"]


# ---- OAuth URL / PKCE construction ----

def test_auth_urls_and_pkce():
    url = appsync.build_google_auth_url("cid-1", state="st", code_challenge="ch")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["client_id"] == ["cid-1"]
    assert "gmail.readonly" in qs["scope"][0]
    assert qs["code_challenge"] == ["ch"] and qs["code_challenge_method"] == ["S256"]
    assert qs["redirect_uri"][0].startswith("http://127.0.0.1:8766/")
    murl = appsync.build_microsoft_auth_url("cid-2", state="st", code_challenge="ch")
    mqs = urllib.parse.parse_qs(urllib.parse.urlparse(murl).query)
    assert "Mail.Read" in mqs["scope"][0] and "offline_access" in mqs["scope"][0]
    verifier, challenge = appsync.pkce_pair()
    assert verifier != challenge and "=" not in challenge and len(challenge) >= 40
    verifier2, _ = appsync.pkce_pair()
    assert verifier2 != verifier  # fresh entropy every time


# ---- Token lifecycle (stubbed HTTP seam) ----

def test_token_refresh_and_private_storage(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec")
    appsync.save_token("google", {"access_token": "old", "refresh_token": "rt-1",
                                  "expires_in": 10})
    path = appsync._data_file("google_token.json")
    stored = json.loads(path.read_text())
    stored["expires_at"] = 1  # force expiry
    path.write_text(json.dumps(stored))
    seen = {}

    def fake_http(method, url, headers=None, form=None, json_body=None, timeout=30.0):
        seen.update(method=method, url=url, form=form or {})
        return {"access_token": "new-acc", "expires_in": 3600}

    monkeypatch.setattr(appsync, "_http_json", fake_http)
    assert appsync._access_token("google") == "new-acc"
    assert seen["form"]["grant_type"] == "refresh_token"
    assert seen["form"]["refresh_token"] == "rt-1"
    assert "oauth2.googleapis.com/token" in seen["url"]
    after = json.loads(path.read_text())
    assert after["access_token"] == "new-acc" and after["refresh_token"] == "rt-1"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0  # 0600: owner only


def test_stubbed_api_calls(monkeypatch):
    _authorise("google", monkeypatch)
    _authorise("microsoft", monkeypatch)
    calls = []

    def fake_http(method, url, headers=None, form=None, json_body=None, timeout=30.0):
        calls.append((method, url))
        assert headers and headers["Authorization"] == "Bearer acc-123"
        if "gmail.googleapis.com" in url and "/messages?" in url:
            return {"messages": [{"id": "m1", "threadId": "t1"}]}
        if "/values/" in url and method == "GET":
            return {"values": [["a", "1"], ["b", "2"]]}
        if "mailFolders/inbox/messages" in url:
            return {"value": [{"id": "x1", "subject": "Hello",
                               "from": {"emailAddress": {"address": "a@b.c"}},
                               "receivedDateTime": "2027-01-01T09:00:00Z",
                               "isRead": False, "bodyPreview": "hi there"}]}
        if "drive/root/children" in url:
            return {"value": [{"name": "Report.docx", "size": 42,
                               "lastModifiedDateTime": "2027-01-01T00:00:00Z",
                               "file": {"mimeType": "application/msword"}}]}
        if "calendars/primary/events" in url and method == "GET":
            return {"items": [{"id": "e1", "summary": "Standup",
                               "start": {"dateTime": "2027-01-01T09:00:00Z"},
                               "end": {"dateTime": "2027-01-01T09:30:00Z"}}]}
        return {}

    monkeypatch.setattr(appsync, "_http_json", fake_http)
    found = tools.execute_tool("gmail_search", {"q": "invoice", "max_results": 5})
    assert found["ok"] is True and found["data"]["messages"][0]["id"] == "m1"
    sheet = tools.execute_tool("gsheets_read", {"spreadsheet_id": "sid",
                                                "range_name": "A1:B2"})
    assert sheet["ok"] is True and sheet["data"]["values"] == [["a", "1"], ["b", "2"]]
    mail = tools.execute_tool("outlook_list", {"top": 3})
    assert mail["ok"] is True and mail["data"]["messages"][0]["subject"] == "Hello"
    drive = tools.execute_tool("onedrive_list", {})
    assert drive["ok"] is True and drive["data"]["items"][0]["name"] == "Report.docx"
    cal = tools.execute_tool("gcal_list", {})
    assert cal["ok"] is True and cal["data"]["events"][0]["summary"] == "Standup"
    assert all("acc-123" not in u for _m, u in calls)  # tokens never in URLs


# ---- Gating matrix ----

READS = ("google_status", "microsoft_status", "phone_doctor", "gmail_search",
         "gmail_read", "gcal_list", "gdrive_list", "gdrive_search",
         "gsheets_read", "outlook_list", "onedrive_list")
WRITES = ("gmail_draft", "gmail_send", "gcal_create", "gsheets_append", "os_setup_run")


def test_apps_gating_matrix():
    for name in READS:
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in WRITES:
        assert tools.TOOLS[name]["approval"] is True, name
        assert governance.classify_tool(name, approval=True) == 3, name


def test_writes_queue_approval_and_screen_secrets():
    res = tools.execute_tool("gmail_send", {"to": "a@b.c", "subject": "Hi", "body": "hello"})
    assert res["ok"] is False and res.get("approval_required") is True
    res = tools.execute_tool("gsheets_append",
                             {"spreadsheet_id": "s", "values": [["x", 1]]})
    assert res["ok"] is False and res.get("approval_required") is True  # validation passed
    secret = tools.execute_tool("gmail_send", {"to": "a@b.c", "subject": "Hi",
                                               "body": "the password is hunter2"},
                                approved=True)
    assert secret["ok"] is False
    assert "sensitive" in secret["error"].lower() or "Refused" in secret["error"]


def test_os_setup_run_is_gated():
    res = tools.execute_tool("os_setup_run", {})
    assert res["ok"] is False and res.get("approval_required") is True
    assert tools.TOOLS["os_setup_run"]["timeout"] >= 900


# ---- Phone doctor + automatic platform-tools ----

def test_phone_doctor_shape():
    report = oscontrol.phone_doctor()
    assert report["checks"] and report["next_action_for_sir"]
    assert "checks" in report and "ready" in report
    if oscontrol._find_adb() is None:
        first = report["checks"][0]
        assert first["check"] == "adb binary" and first["ok"] is False
        assert "setup_os_control.py --install" in first["detail"]
        assert report["ready"] is False
    via_tool = tools.execute_tool("phone_doctor", {})
    assert via_tool["ok"] is True


def test_ensure_platform_tools_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(oscontrol, "_TOOLS_DIR", tmp_path / "platform-tools")
    monkeypatch.setattr(oscontrol.shutil, "which", lambda *a, **k: None)
    with pytest.raises(oscontrol.OSControlError) as excinfo:
        oscontrol.ensure_platform_tools(download=False)
    assert "dl.google.com" in str(excinfo.value)

    import urllib.error

    def failing_urlopen(*a, **k):
        raise urllib.error.URLError("blocked in test")

    monkeypatch.setattr(oscontrol.urllib.request, "urlopen", failing_urlopen)
    with pytest.raises(oscontrol.OSControlError) as excinfo:
        oscontrol.ensure_platform_tools(download=True)
    assert "Automatic platform-tools download failed" in str(excinfo.value)


def test_ensure_platform_tools_download_success(monkeypatch, tmp_path):
    monkeypatch.setattr(oscontrol, "_TOOLS_DIR", tmp_path / "platform-tools")
    monkeypatch.setattr(oscontrol.shutil, "which", lambda *a, **k: None)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("platform-tools/adb", "#!/bin/sh\necho stub adb\n")
    payload = buffer.getvalue()

    class FakeResp:
        def __init__(self, data):
            self._bio = io.BytesIO(data)

        def read(self, n=-1):
            return self._bio.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(oscontrol.urllib.request, "urlopen",
                        lambda *a, **k: FakeResp(payload))
    ensured = oscontrol.ensure_platform_tools(download=True)
    assert ensured["source"].startswith("auto-downloaded")
    assert os.path.exists(ensured["adb_path"])
    # Second call uses the bundled copy — no double download.
    assert oscontrol.ensure_platform_tools()["source"].startswith("bundled")


# ---- Scripts: dry runs + pairing check (hermetic, no network/devices) ----

def _run_script(path, *args):
    return subprocess.run([sys.executable, os.path.join(ROOT, path), *args],
                          capture_output=True, text=True, timeout=60)


def test_connect_scripts_dry_run():
    proc = _run_script("scripts/connect_google.py", "--dry-run")
    assert proc.returncode == 0 and "accounts.google.com" in proc.stdout
    proc = _run_script("scripts/connect_microsoft.py", "--dry-run")
    assert proc.returncode == 0 and "login.microsoftonline.com" in proc.stdout


def test_pair_phone_check_diagnoses():
    proc = _run_script("scripts/pair_phone.py", "--check")
    assert proc.returncode in (0, 1)
    out = (proc.stdout + proc.stderr).lower()
    assert "adb" in out  # either "not found + automatic fix" or device guidance


def test_setup_dry_run_mentions_automatic_platform_tools():
    proc = _run_script("scripts/setup_os_control.py", "--dry-run")
    assert proc.returncode == 0
    assert "platform-tools plan" in proc.stdout
    assert "dl.google.com" in proc.stdout


def test_apps_endpoints_wired():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    for path in ("/api/apps/google/status", "/api/apps/microsoft/status",
                 "/api/phone/doctor"):
        assert client.get(path).status_code in (200, 401), path
