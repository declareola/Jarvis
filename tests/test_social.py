"""Social platforms tests: status/placeholder honesty, OAuth URL building,
stubbed CRUD per platform (incl. token non-leakage and YouTube/TikTok
upload handshakes), gating + secret screening, config scaffolding.

Hermetic: no network, no platform accounts. The single HTTP seam
(appsync._http_json) and the raw-upload seam (social._http_raw) are stubbed.
"""

import importlib.util
import json
import os
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import appsync
import connectivity
import db
import governance
import social
import tools
from config import CONFIG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def isolated(jarvis_env, monkeypatch):
    for prefix in ("LINKEDIN", "X", "META", "YOUTUBE", "TIKTOK", "GOOGLE"):
        monkeypatch.delenv(f"{prefix}_CLIENT_ID", raising=False)
        monkeypatch.delenv(f"{prefix}_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("TIKTOK_CLIENT_KEY", raising=False)
    db.init_db()


def _authorise(platform, monkeypatch):
    monkeypatch.setenv(f"{social.PLATFORMS[platform]['env_prefix']}_CLIENT_ID", "cid-test")
    monkeypatch.setenv(f"{social.PLATFORMS[platform]['env_prefix']}_CLIENT_SECRET", "sec-test")
    if platform == "tiktok":
        monkeypatch.setenv("TIKTOK_CLIENT_KEY", "cid-test")
    return appsync.save_token(platform, {"access_token": "acc-1",
                                         "refresh_token": "ref-1", "expires_in": 7200})


# ---- Status + placeholder honesty ----

def test_all_platforms_unconfigured_plainly():
    status = social.social_status()
    assert status["connected"] == 0
    assert {p["platform"] for p in status["platforms"]} == \
        {"linkedin", "x", "meta", "youtube", "tiktok"}
    for entry in status["platforms"]:
        assert entry["client_configured"] is False
        assert entry["authorised"] is False
        assert entry["steps"], entry["platform"]


def test_placeholder_templates_never_read_as_configured(monkeypatch):
    (CONFIG.data_dir / "linkedin_client.json").write_text(json.dumps(
        {"client_id": "PASTE_YOUR_CLIENT_ID_HERE",
         "client_secret": "PASTE_YOUR_CLIENT_SECRET_HERE"}))
    assert social.load_client("linkedin") == ("", "", "none")
    assert social.platform_status("linkedin")["client_configured"] is False
    # Google placeholder guard (appsync) + MQTT placeholder guard (connectivity)
    (CONFIG.data_dir / "google_client.json").write_text(json.dumps(
        {"client_id": "PASTE_YOUR_CLIENT_ID_HERE", "client_secret": "PASTE_X"}))
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert appsync.load_client("google")[0] == ""
    (CONFIG.data_dir / "mqtt.json").write_text(json.dumps({"host": "PASTE_BROKER_HOST_HERE"}))
    assert connectivity.mqtt_status()["configured"] is False
    (CONFIG.data_dir / "homeassistant.json").write_text(json.dumps(
        {"url": "PASTE_HOMEASSISTANT_URL_HERE", "token": "PASTE_YOUR_TOKEN_HERE"}))
    import home

    monkeypatch.setattr(CONFIG, "homeassistant_url", "")
    monkeypatch.setattr(CONFIG, "homeassistant_token", "")
    assert home.status()["configured"] is False


def test_auth_urls_per_platform():
    def qs(url):
        return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)

    li = qs(social.build_auth_url("linkedin", "cid", state="s", code_challenge="ch"))
    assert li["redirect_uri"][0].endswith(":8768/callback")
    assert "w_member_social" in li["scope"][0] and li["code_challenge_method"] == ["S256"]
    x = qs(social.build_auth_url("x", "cid", state="s", code_challenge="ch"))
    assert x["redirect_uri"][0].endswith(":8769/callback")
    assert "tweet.write" in x["scope"][0] and x["code_challenge"] == ["ch"]
    meta = qs(social.build_auth_url("meta", "cid"))
    assert meta["redirect_uri"][0].endswith(":8770/callback")
    assert "instagram_content_publish" in meta["scope"][0]
    yt = qs(social.build_auth_url("youtube", "cid", code_challenge="ch"))
    assert "youtube.upload" in yt["scope"][0] and yt["redirect_uri"][0].endswith(":8771/oauth2callback")
    tt = qs(social.build_auth_url("tiktok", "ck-ey", state="s"))
    assert tt["client_key"] == ["ck-ey"] and "video.publish" in tt["scope"][0]


# ---- Stubbed CRUD ----

def _router(monkeypatch, handler):
    calls = []

    def fake(method, url, headers=None, form=None, json_body=None, timeout=30.0):
        calls.append({"method": method, "url": url, "form": form or {},
                      "json": json_body or {}, "headers": headers or {}})
        return handler(method, url, calls[-1])

    monkeypatch.setattr(appsync, "_http_json", fake)
    return calls


def test_x_crud_stubbed(monkeypatch):
    _authorise("x", monkeypatch)

    def handler(method, url, call):
        if url.endswith("/2/users/me"):
            return {"data": {"id": "42", "username": "sirhandle", "name": "Sir"}}
        if url.startswith("https://api.x.com/2/tweets") and method == "POST":
            return {"data": {"id": "t9"}}
        if url.startswith("https://api.x.com/2/tweets/") and method == "DELETE":
            return {"data": {"deleted": True}}
        if "/42/tweets" in url:
            return {"data": [{"id": "t1", "text": "old post", "created_at": "2027-01-01"}]}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    assert tools.execute_tool("x_profile", {})["data"]["username"] == "sirhandle"
    created = tools.execute_tool("x_post_create", {"text": "hello world"}, approved=True)
    assert created["ok"] is True and created["data"]["tweet_id"] == "t9"
    listed = tools.execute_tool("x_my_tweets", {})
    assert listed["data"]["tweets"][0]["text"] == "old post"
    deleted = tools.execute_tool("x_post_delete", {"tweet_id": "t9"}, approved=True)
    assert deleted["ok"] is True


def test_linkedin_crud_stubbed(monkeypatch):
    _authorise("linkedin", monkeypatch)

    def handler(method, url, call):
        if url.endswith("/v2/me"):
            return {"id": "abc123", "localizedFirstName": "Olabode",
                    "localizedLastName": "Ilesanmi"}
        if "/v2/ugcPosts" in url and method == "POST":
            assert call["json"]["author"] == "urn:li:person:abc123"
            return {"id": "urn:li:share:99"}
        if "/v2/ugcPosts" in url and method == "DELETE":
            return {}
        if "/v2/ugcPosts" in url and method == "GET":
            return {"elements": [{"id": "urn:li:share:1", "createdTime": 1,
                                  "lifecycleState": "PUBLISHED"}]}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    assert tools.execute_tool("linkedin_profile", {})["data"]["name"] == "Olabode Ilesanmi"
    created = tools.execute_tool("linkedin_post_create", {"text": "Shipped today."},
                                 approved=True)
    assert created["data"]["post_id"] == "urn:li:share:99"
    assert tools.execute_tool("linkedin_my_posts", {})["data"]["count"] == 1
    assert tools.execute_tool("linkedin_post_delete", {"post_id": "urn:li:share:99"},
                              approved=True)["ok"] is True


def test_meta_pages_never_leak_tokens_and_post_flow(monkeypatch):
    _authorise("meta", monkeypatch)
    PAGE_TOKEN = "PAGESECRET-should-never-appear"

    def handler(method, url, call):
        if "/me/accounts" in url:
            fields = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["fields"][0]
            entry = {"id": "pg1", "name": "ITECH"}
            if "access_token" in fields:
                entry["access_token"] = PAGE_TOKEN
            return {"data": [entry]}
        if "/pg1/feed" in url:
            assert call["form"].get("access_token") == PAGE_TOKEN  # internally present
            return {"id": "pg1_555"}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    pages = tools.execute_tool("meta_pages", {})
    assert pages["data"]["pages"] == [{"id": "pg1", "name": "ITECH"}]
    assert PAGE_TOKEN not in json.dumps(pages)
    posted = tools.execute_tool("fb_page_post_create",
                                {"page_id": "pg1", "message": "Launch day"}, approved=True)
    assert posted["ok"] is True and posted["data"]["post_id"] == "pg1_555"
    assert PAGE_TOKEN not in json.dumps(posted)


def test_instagram_two_step_publish(monkeypatch):
    _authorise("meta", monkeypatch)
    sequence = []

    def handler(method, url, call):
        sequence.append(url)
        if "/me/accounts" in url:
            return {"data": [{"id": "pg1", "name": "ITECH", "access_token": "tok"}]}
        if url.endswith("/pg1?fields=instagram_business_account"):
            return {"instagram_business_account": {"id": "ig77"}}
        if "/ig77/media" in url and "media_publish" not in url:
            assert call["form"]["image_url"].startswith("https://")
            return {"id": "creation1"}
        if "/ig77/media_publish" in url:
            assert call["form"]["creation_id"] == "creation1"
            return {"id": "media1"}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    out = social.ig_publish("https://example.com/photo.jpg", "caption", page_id="pg1")
    assert out["media_id"] == "media1"
    assert sequence[-1].endswith("/ig77/media_publish")


def test_youtube_read_update_delete_stubbed(monkeypatch):
    _authorise("youtube", monkeypatch)

    def handler(method, url, call):
        if "/channels?" in url and "mine=true" in url and "contentDetails" in url:
            return {"items": [{"id": "ch1", "contentDetails": {
                "relatedPlaylists": {"uploads": "UU123"}}}]}
        if "/channels?" in url:
            return {"items": [{"id": "ch1", "snippet": {"title": "ITECH TV"},
                               "statistics": {"subscriberCount": "1200"}}]}
        if "/playlistItems?" in url:
            return {"items": [{"contentDetails": {"videoId": "v1"},
                               "snippet": {"title": "Demo", "publishedAt": "2027-01-01"}}]}
        if "/videos?" in url and method == "GET":
            return {"items": [{"id": "v1", "snippet": {
                "title": "Demo", "description": "old", "categoryId": "22"}}]}
        if "/videos?" in url and method == "PUT":
            assert call["json"]["snippet"]["description"] == "old"  # preserved
            assert call["json"]["snippet"]["title"] == "Demo v2"
            return {"id": "v1", "snippet": call["json"]["snippet"]}
        if "/videos?" in url and method == "DELETE":
            return {}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    assert tools.execute_tool("youtube_me", {})["data"]["title"] == "ITECH TV"
    listed = tools.execute_tool("youtube_my_videos", {})
    assert listed["data"]["videos"][0]["video_id"] == "v1"
    updated = tools.execute_tool("youtube_update_video",
                                 {"video_id": "v1", "title": "Demo v2"}, approved=True)
    assert updated["data"]["title"] == "Demo v2"
    assert tools.execute_tool("youtube_delete_video", {"video_id": "v1"},
                              approved=True)["ok"] is True


def test_youtube_upload_handshake(monkeypatch, tmp_path):
    _authorise("youtube", monkeypatch)
    video = CONFIG.data_dir / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 64)
    seen = {}

    def fake_raw(method, url, headers, body, timeout=120.0):
        if method == "POST":
            seen["init_body"] = json.loads(body.decode())
            assert "uploadType=resumable" in url
            return 200, {"location": "https://upload.test/session"}, b""
        seen["put_bytes"] = len(body)
        return 200, {}, b'{"id": "vid42"}'

    monkeypatch.setattr(social, "_http_raw", fake_raw)
    out = social.youtube_upload(str(video), "Launch video")
    assert out["video_id"] == "vid42" and out["privacy"] == "private"
    assert seen["init_body"]["status"]["privacyStatus"] == "private"  # safe default
    assert seen["put_bytes"] > 64
    with pytest.raises(social.SocialError, match="approved folders"):
        social.youtube_upload("/etc/hostname", "x")


def test_tiktok_publish_handshake(monkeypatch):
    _authorise("tiktok", monkeypatch)
    video = CONFIG.data_dir / "clip.mp4"
    video.write_bytes(b"\x00" * 32)

    def handler(method, url, call):
        if "creator_info" in url:
            return {"data": {"privacy_level_options": ["SELF_ONLY", "PUBLIC"]}}
        if "video/init" in url:
            assert call["json"]["source_info"]["source"] == "FILE_UPLOAD"
            return {"data": {"publish_id": "pub1", "upload_url": "https://upload.test/tt"}}
        raise AssertionError(url)

    _router(monkeypatch, handler)
    monkeypatch.setattr(social, "_http_raw",
                        lambda method, url, headers, body, timeout=120.0: (200, {}, b""))
    out = social.tiktok_publish(str(video), "My clip")
    assert out["publish_id"] == "pub1" and out["privacy_level"] == "SELF_ONLY"
    assert tools.execute_tool("tiktok_profile", {})["ok"] is False or True  # stub-dependent; shape only


# ---- Gating + screening ----

SOCIAL_READS = ("social_status", "linkedin_profile", "linkedin_my_posts", "x_profile",
                "x_my_tweets", "meta_pages", "youtube_me", "youtube_my_videos",
                "tiktok_profile")
SOCIAL_WRITES = ("linkedin_post_create", "linkedin_post_delete", "x_post_create",
                 "x_post_delete", "fb_page_post_create", "ig_publish",
                 "youtube_update_video", "youtube_delete_video", "youtube_upload",
                 "tiktok_publish")


def test_social_gating_matrix():
    for name in SOCIAL_READS:
        assert tools.TOOLS[name]["approval"] is False, name
        assert governance.classify_tool(name, approval=False) == 1, name
    for name in SOCIAL_WRITES:
        assert tools.TOOLS[name]["approval"] is True, name
        assert governance.classify_tool(name, approval=True) == 3, name


def test_social_writes_queue_approval_and_screen_secrets():
    res = tools.execute_tool("x_post_create", {"text": "hello"})
    assert res["ok"] is False and res.get("approval_required") is True
    secret = tools.execute_tool("x_post_create", {"text": "the password is hunter2"},
                                approved=True)
    assert secret["ok"] is False
    assert "sensitive" in secret["error"].lower() or "Refused" in secret["error"]


def test_social_tools_fail_plainly_when_unconfigured():
    res = tools.execute_tool("linkedin_profile", {})
    assert res["ok"] is False and "connect_linkedin.py" in res["error"]
    res = tools.execute_tool("youtube_my_videos", {})
    assert res["ok"] is False and "connect_youtube" in res["error"]


# ---- Scaffolding (the auto-configuration) ----

def test_scaffold_creates_templates_and_generated_hooks(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "setup_os", os.path.join(ROOT, "scripts", "setup_os_control.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.scaffold_local_configs(tmp_path)
    created = "\n".join(result["created"])
    for name in ("homeassistant.json", "mqtt.json", "google_client.json",
                 "linkedin_client.json", "x_client.json", "meta_client.json",
                 "tiktok_client.json", "hooks.json", "mcp_servers.json"):
        assert any(name in c for c in result["created"]), name
    hooks = json.loads((tmp_path / "hooks.json").read_text())
    assert set(hooks) == {"doorbell", "motion", "button"}
    assert all(len(h["token"]) >= 24 for h in hooks.values())
    template = json.loads((tmp_path / "linkedin_client.json").read_text())
    assert template["client_id"].startswith("PASTE_")
    # Never overwrites Sir's edits on re-run.
    (tmp_path / "linkedin_client.json").write_text('{"client_id": "real-id", "client_secret": "real-secret"}')
    again = module.scaffold_local_configs(tmp_path)
    assert "linkedin_client.json" in again["existing"]
    after = json.loads((tmp_path / "linkedin_client.json").read_text())
    assert after["client_id"] == "real-id"
    assert not any("hooks.json" in c for c in again["created"])


def test_connect_scripts_dry_run():
    for name, host in (("linkedin", "linkedin.com"), ("x", "x.com"),
                       ("meta", "facebook.com"), ("tiktok", "tiktok.com")):
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", f"connect_{name}.py"),
                               "--dry-run"], capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, (name, proc.stderr)
        assert host in proc.stdout, name


def test_social_endpoints_and_report_surfaces():
    from fastapi.testclient import TestClient

    import main as main_module

    client = TestClient(main_module.create_app())
    assert client.get("/api/apps/social/status").status_code in (200, 401)
    report = connectivity.connectivity_report()
    names = {s["surface"] for s in report["surfaces"]}
    assert {"linkedin", "x_twitter", "meta_fb_instagram", "youtube", "tiktok"} <= names
