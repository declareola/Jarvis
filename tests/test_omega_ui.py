"""OMEGA Executive Dashboard UI (Sir's design reference, docs/OMEGA_UI_REFERENCE.png):
the animated HUD dashboard is the default view, fed by live registers, with
all pre-existing views preserved beneath it. Figures in the mockup (fake net
worth, project percentages) must never be hard-coded into the UI."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from main import app

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {"X-Jarvis-Token": "test-token"}


def _read(path: str) -> str:
    return (ROOT / "frontend" / path).read_text(encoding="utf-8")


def test_omega_dashboard_is_default_view(jarvis_env):
    html = _read("index.html")
    assert 'id="view-omega"' in html
    assert 'data-view="omega"' in html
    assert 'class="view active"' in html.split('id="view-omega"')[1][:60]
    # chat is no longer the default-active section but still exists
    assert 'id="view-chat"' in html
    for view in ("briefing", "mission", "wealth", "memory", "projects",
                 "reminders", "email", "files", "approvals", "log", "settings"):
        assert f'id="view-{view}"' in html, view


def test_omega_dashboard_panels_and_globe(jarvis_env):
    html = _read("index.html")
    for marker in ("J.A.R.V.I.S.", "Wealth &amp; Growth", "Top Opportunities",
                   "Operations Command", "omega-ops",
                   "Active Projects", "Daily Briefing", "Key Metrics",
                   "Strategic Insight", "Quick Actions", "Execute Plan",
                   "System Status", "omega-ask-form", "globe-svg",
                   "What would you like me to do, Sir?"):
        assert marker in html, marker
    # animated wireframe globe parts
    for cls in ("meridian m1", "meridian m6", "orbit-ring", "pedestal",
                "globe-nameplate", "node n1"):
        assert cls in html, cls


def test_omega_dashboard_never_hardcodes_mockup_figures(jarvis_env):
    html = _read("index.html")
    app_js = _read("app.js")
    for fake in ("1,002,450,000", "$342M", "$120M", "1.002B", "92%", "78%"):
        assert fake not in html, fake
        assert fake not in app_js, fake


def test_omega_styles_animated_with_reduced_motion(jarvis_env):
    css = _read("styles.css")
    for marker in ("@keyframes meridianSpin", "@keyframes spinSlow",
                   "@keyframes waveBounce", "@keyframes livePulse",
                   "@keyframes executePulse", "@keyframes hudFadeUp",
                   "prefers-reduced-motion", ".omega-grid", ".globe-svg",
                   ".hud-tile"):
        assert marker in css, marker


def test_omega_js_live_wiring(jarvis_env):
    js = _read("app.js")
    for marker in ("refreshOmega", "/api/wealth/command-centre",
                   "/api/wealth/daily-briefing", "startOmegaClock",
                   "Africa/Lagos", "askJarvis", "omegaCountUp",
                   "/api/ops/dashboard", "omega-ops"):
        assert marker in js, marker
    # service worker cache bumped so installed PWAs pick up the new shell
    sw = _read("service-worker.js")
    assert "jarvis-shell-v12" in sw


def test_omega_dashboard_served_over_http(jarvis_env):
    with TestClient(app) as client:
        page = client.get("/", headers=HEADERS)
        assert page.status_code == 200
        assert "view-omega" in page.text
        css = client.get("/styles.css", headers=HEADERS)
        assert css.status_code == 200
        assert "@keyframes meridianSpin" in css.text
        js = client.get("/app.js", headers=HEADERS)
        assert js.status_code == 200
        assert "refreshOmega" in js.text
