"""Access everywhere, safely: security headers, auth throttling, cron tick,
breaking-news monitor, feedback/learning loop, memory-use tracking, PWA assets."""

from __future__ import annotations

import briefing
import db
import learning
import news as news_module
import sysmon
import webread
from config import CONFIG
from main import app
from fastapi.testclient import TestClient
from tools import execute_tool

HEADERS = {"X-Jarvis-Token": "test-token"}
WRONG = {"X-Jarvis-Token": "wrong-token"}


# ---- Security headers & throttling ----

def test_security_headers_and_no_store(jarvis_env):
    with TestClient(app) as client:
        page = client.get("/")
        assert page.headers["x-content-type-options"] == "nosniff"
        assert page.headers["x-frame-options"] == "DENY"
        assert page.headers["referrer-policy"] == "no-referrer"
        csp = page.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        status = client.get("/api/status")
        assert status.headers["cache-control"] == "no-store"


def test_auth_throttling_locks_then_recovers(jarvis_env, monkeypatch):
    monkeypatch.setattr(CONFIG, "auth_max_failures", 3)
    monkeypatch.setattr(CONFIG, "auth_lockout_seconds", 60)
    with TestClient(app) as client:
        for _ in range(3):
            assert client.post("/api/auth", headers=WRONG).status_code == 401
        # Even the correct token is refused during lockout.
        assert client.get("/api/memories", headers=HEADERS).status_code == 429
    events = db.list_security_events(kind="auth_lockout")
    assert events and "locked out" in events[0]["detail"]

    import security

    security.reset_auth_throttle()
    with TestClient(app) as client:
        assert client.get("/api/memories", headers=HEADERS).status_code == 200


def test_security_audit_has_exposure_checks(jarvis_env):
    audit = sysmon.security_audit()
    names = {c["name"] for c in audit["checks"]}
    assert {"auth_throttling", "security_headers", "bind_address", "token_entropy", "auth_lockout_history"} <= names


def test_cron_tick_secret_gating(jarvis_env, monkeypatch):
    with TestClient(app) as client:
        monkeypatch.setattr(CONFIG, "cron_secret", "")
        assert client.get("/api/cron/tick").status_code == 403

        monkeypatch.setattr(CONFIG, "cron_secret", "tick-secret-123")
        assert client.get("/api/cron/tick").status_code == 401
        assert client.get("/api/cron/tick", headers={"Authorization": "Bearer nope"}).status_code == 401
        ok = client.get("/api/cron/tick", headers={"Authorization": "Bearer tick-secret-123"})
        assert ok.status_code == 200, ok.text
        assert ok.json()["ok"] is True


# ---- Breaking-news monitor ----

def _fake_feed(url, limit=10):
    return {
        "url": url, "feed_title": "Example Wire", "warnings": [],
        "entries": [
            {"title": "Breaking: Magnitude 6 earthquake strikes coastal city",
             "link": "https://example.com/quake", "published": "Tue, 30 Dec 2026 08:00:00 GMT",
             "summary": "A strong earthquake was felt across the region."},
            {"title": "Local festival announces parade route",
             "link": "https://example.com/parade", "published": "Tue, 30 Dec 2026 07:00:00 GMT",
             "summary": "Organisers published the route for Saturday."},
        ],
    }


def test_news_poll_dedupes_and_flags_breaking(jarvis_env, monkeypatch):
    monkeypatch.setattr(webread, "fetch_feed_entries", _fake_feed)
    result = news_module.poll_feeds(feeds=["https://example.com/feed"])
    assert result["new_items"] == 2
    assert result["breaking_new"] == 1

    again = news_module.poll_feeds(feeds=["https://example.com/feed"])
    assert again["new_items"] == 0  # dedupe by URL

    breaking = news_module.breaking_news(limit=5)
    assert breaking["count"] == 1 and breaking["items"][0]["source"] == "Example Wire"
    assert breaking["items"][0]["published_at"] == "2026-12-30T08:00:00+00:00"

    notifications = db.list_notifications(limit=10)
    assert any(n["kind"] == "breaking_news" for n in notifications)

    via_tool = execute_tool("latest_news", {"limit": 5})
    assert via_tool["ok"] is True and via_tool["data"]["count"] == 2
    poll_tool = execute_tool("poll_news_now", {})
    assert poll_tool["ok"] is True and poll_tool["data"]["new_items"] == 0


def test_news_in_briefing_and_api(jarvis_env, monkeypatch):
    monkeypatch.setattr(webread, "fetch_feed_entries", _fake_feed)
    news_module.poll_feeds(feeds=["https://example.com/feed"])

    data = briefing.build_briefing()
    assert data["news"]["has_breaking"] is True
    assert data["news"]["breaking"][0]["title"].startswith("Breaking:")
    assert any("breaking" in note.lower() for note in data["notes"])

    with TestClient(app) as client:
        listing = client.get("/api/news?limit=5", headers=HEADERS)
        assert listing.status_code == 200 and listing.json()["count"] == 2
        breaking = client.get("/api/news/breaking", headers=HEADERS)
        assert breaking.json()["unseen_count"] == 1
        seen = client.post("/api/news/seen", headers=HEADERS, json={})
        assert seen.json()["marked"] >= 1
        assert client.get("/api/news/breaking", headers=HEADERS).json()["unseen_count"] == 0
        polled = client.post("/api/news/poll", headers=HEADERS, json={})
        assert polled.status_code == 200 and polled.json()["new_items"] == 0


# ---- Feedback & learning loop ----

def test_feedback_learning_review_and_lesson(jarvis_env):
    rated = execute_tool("record_feedback", {"message_id": "m1", "rating": -1, "note": "Too vague about dates"})
    assert rated["ok"] is True
    bad = execute_tool("record_feedback", {"message_id": "m2", "rating": 0})
    assert bad["ok"] is False  # invalid rating refused, never guessed

    lesson = execute_tool("record_learning", {"content": "Sir prefers Lagos time stated before UTC."})
    assert lesson["ok"] is True, lesson
    assert lesson["data"]["memory"]["content"].startswith("Learned:")
    learned = db.list_memories(category="preference", query="Lagos time stated")
    assert learned

    review = learning.learning_review(save=True)
    assert review["feedback"]["down"] == 1
    assert review["review_id"]
    assert db.list_learning_reviews(limit=1)[0]["review_id"] == review["review_id"]

    via_tool = execute_tool("learning_review", {})
    assert via_tool["ok"] is True and "summary" in via_tool["data"]


def test_feedback_and_learning_api(jarvis_env):
    with TestClient(app) as client:
        ok = client.post("/api/feedback", headers=HEADERS, json={"rating": 1, "note": "Clear and fast"})
        assert ok.status_code == 200
        bad = client.post("/api/feedback", headers=HEADERS, json={"rating": 5})
        assert bad.status_code == 400
        review = client.get("/api/learning/review", headers=HEADERS)
        assert review.status_code == 200 and "summary" in review.json()
        events = client.get("/api/security/events", headers=HEADERS)
        assert events.status_code == 200


def test_memory_use_tracking(jarvis_env):
    memory = db.add_memory("project", "Harbour lantern festival uses blue lanterns", "test")
    assert memory["use_count"] == 0
    db.search_memories("harbour lanterns festival")
    stored = db.get_memory(memory["id"])
    assert stored["use_count"] >= 1 and stored["last_used_at"]
    report = db.memory_usage_report()
    assert report["ever_used"] >= 1


# ---- PWA / mobile assets ----

def test_pwa_assets_served(jarvis_env):
    with TestClient(app) as client:
        manifest = client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert "json" in manifest.headers["content-type"]
        body = manifest.json()
        assert body["display"] == "standalone" and body["start_url"] == "/"

        sw = client.get("/service-worker.js")
        assert sw.status_code == 200 and "jarvis-shell" in sw.text

        offline = client.get("/offline.html")
        assert offline.status_code == 200 and "offline" in offline.text.lower()

        icon = client.get("/icons/icon-512.png")
        assert icon.status_code == 200 and icon.headers["content-type"] == "image/png"
        assert icon.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert client.get("/icons/evil.png").status_code == 404

        status = client.get("/api/status").json()
        assert status["access"]["pwa"] is True and status["news"]["configured"] is True
