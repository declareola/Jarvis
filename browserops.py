"""Optional Playwright browser automation (department 09).

A real Chromium-driven browser for public web pages: snapshots (title, text,
links, controls), interactions (click/fill/press behind approval), and
screenshots into approved folders. It fails plainly when Playwright or its
browser build is not installed; JARVIS never pretends to have browsed.

Safety: only public http(s) URLs (the same SSRF guard as web reading), every
sub-request is re-checked and non-public requests are aborted, interactions
require the approval gate, and screenshots can only land inside approved
folders (the caller resolves the path).
"""

from __future__ import annotations

import glob
import importlib.util
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from config import CONFIG


class BrowserError(Exception):
    pass


def _playwright():
    if importlib.util.find_spec("playwright") is None:
        return None
    try:
        from playwright.sync_api import sync_playwright

        return sync_playwright
    except Exception:  # noqa: BLE001
        return None


def _browser_candidates() -> list[str]:
    roots = []
    env_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env_root:
        roots.append(env_root)
    roots.append(str(Path.home() / ".cache" / "ms-playwright"))
    roots.append(str(Path.home() / "Library" / "Caches" / "ms-playwright"))
    candidates: list[str] = []
    patterns = ("chromium-*/chrome-linux/chrome", "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
                "chromium_headless_shell-*/chrome-linux/headless_shell", "chromium-*/chrome-win/chrome.exe")
    for root in roots:
        for pattern in patterns:
            candidates.extend(glob.glob(os.path.join(root, pattern)))
    return sorted(set(candidates))


def browser_status() -> dict[str, Any]:
    package = _playwright() is not None
    candidates = _browser_candidates()
    executable = candidates[0] if candidates else None
    available = bool(package and executable)
    detail = (
        "Playwright browser ready."
        if available else
        "Playwright package is installed but no Chromium build was found. Run: playwright install chromium"
        if package else
        "Playwright is not installed. Install requirements-local.txt and run: playwright install chromium"
    )
    return {"package_installed": package, "browser_executable": executable, "available": available,
            "headless": CONFIG.browser_headless, "detail": detail}


def _validate_target(url: str) -> str:
    import webread

    try:
        return webread.validate_public_url(url)
    except webread.WebReadError as exc:
        raise BrowserError(str(exc)) from exc


def _open_page(url: str, sync_playwright):
    import webread

    clean = _validate_target(url)
    playwright = sync_playwright().__enter__()
    browser = playwright.chromium.launch(headless=CONFIG.browser_headless)
    context = browser.new_context(viewport={"width": 1280, "height": 800})

    def guard(route, request):
        parsed = urlparse(request.url)
        if parsed.scheme in {"http", "https"} and parsed.hostname and webread._host_is_public(parsed.hostname):
            route.continue_()
        elif parsed.scheme in {"http", "https"}:
            route.abort()
        else:
            route.continue_()

    context.route("**/*", guard)
    page = context.new_page()
    page.goto(clean, wait_until="domcontentloaded", timeout=20_000)
    try:
        page.wait_for_load_state("networkidle", timeout=3_000)
    except Exception:  # noqa: BLE001 - many pages never go idle; snapshot what loaded
        pass
    final_url = page.url
    parsed_final = urlparse(final_url)
    if parsed_final.hostname and not webread._host_is_public(parsed_final.hostname):
        browser.close()
        raise BrowserError("Refused: the browser ended on a non-public address (SSRF guard).")
    return playwright, browser, page


def _page_snapshot(page) -> dict[str, Any]:
    try:
        data = page.evaluate("""() => {
          const text = (document.body && document.body.innerText || '').slice(0, 12000);
          const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 40)
            .map(a => ({text: (a.innerText || a.href || '').trim().slice(0, 160), href: a.href}));
          const controls = Array.from(document.querySelectorAll('button, input, select, textarea')).slice(0, 40)
            .map(el => ({tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '',
                         name: el.getAttribute('name') || '', placeholder: el.getAttribute('placeholder') || '',
                         text: (el.innerText || el.value || '').trim().slice(0, 120)}));
          return {title: document.title || '', text, links, controls};
        }""")
    except Exception as exc:  # noqa: BLE001
        raise BrowserError(f"The browser could not read the page ({exc.__class__.__name__}).") from exc
    return {
        "url": page.url, "title": data.get("title") or "", "text": (data.get("text") or "")[:12000],
        "links": data.get("links") or [], "controls": data.get("controls") or [],
    }


def snapshot(url: str) -> dict[str, Any]:
    sync_playwright = _playwright()
    if sync_playwright is None or not _browser_candidates():
        raise BrowserError("Browser automation is not installed here. " + browser_status()["detail"] + " No page was opened.")
    playwright = browser = None
    try:
        playwright, browser, page = _open_page(url, sync_playwright)
        return _page_snapshot(page)
    except BrowserError:
        raise
    except Exception as exc:  # noqa: BLE001 - plain failure, never invented page content
        raise BrowserError(f"Browser snapshot failed ({exc.__class__.__name__}). No page content invented.") from exc
    finally:
        try:
            if browser:
                browser.close()
            if playwright:
                playwright.__exit__(None, None, None)
        except Exception:  # noqa: BLE001
            pass


def interact(url: str, action: str, selector: str = "", text: str = "", key: str = "") -> dict[str, Any]:
    sync_playwright = _playwright()
    if sync_playwright is None or not _browser_candidates():
        raise BrowserError("Browser automation is not installed here. " + browser_status()["detail"] + " No action taken.")
    action = (action or "").strip().lower()
    if action not in {"click", "fill", "press"}:
        raise BrowserError("Browser action must be click, fill or press.")
    if not selector and action in {"click", "fill"}:
        raise BrowserError("A CSS selector is required for click/fill actions.")
    playwright = browser = None
    try:
        playwright, browser, page = _open_page(url, sync_playwright)
        if action == "click":
            page.click(selector, timeout=10_000)
        elif action == "fill":
            page.fill(selector, text, timeout=10_000)
        else:
            if not key:
                raise BrowserError("A key is required for the press action, e.g. Enter.")
            if selector:
                page.press(selector, key, timeout=10_000)
            else:
                page.keyboard.press(key)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=5_000)
        except Exception:  # noqa: BLE001
            pass
        result = _page_snapshot(page)
        result.update({"action": action, "selector": selector or None})
        return result
    except BrowserError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BrowserError(f"Browser interaction failed ({exc.__class__.__name__}). The page action may not have completed; check before retrying.") from exc
    finally:
        try:
            if browser:
                browser.close()
            if playwright:
                playwright.__exit__(None, None, None)
        except Exception:  # noqa: BLE001
            pass


def screenshot(url: str, output_path: Path) -> dict[str, Any]:
    sync_playwright = _playwright()
    if sync_playwright is None or not _browser_candidates():
        raise BrowserError("Browser automation is not installed here. " + browser_status()["detail"] + " No screenshot taken.")
    playwright = browser = None
    try:
        playwright, browser, page = _open_page(url, sync_playwright)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output_path), full_page=True)
        return {"url": page.url, "title": page.title(), "path": str(output_path),
                "bytes": output_path.stat().st_size if output_path.exists() else 0}
    except BrowserError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BrowserError(f"Browser screenshot failed ({exc.__class__.__name__}).") from exc
    finally:
        try:
            if browser:
                browser.close()
            if playwright:
                playwright.__exit__(None, None, None)
        except Exception:  # noqa: BLE001
            pass
