"""Home Assistant integration (department 14: physical environment).

Local REST API client using the long-lived token Sir creates in Home
Assistant, kept only in .env. Reads (entity states, service catalogue) need
no approval; calling a service changes the physical world, so that tool is
approval-gated in the tool registry. When Home Assistant is not configured
or unreachable, failures are plain — JARVIS never invents a room state.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from config import CONFIG

ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
NAME_RE = re.compile(r"^[a-z0-9_]+$")


class HomeAssistantError(Exception):
    pass


def _ensure_file_config() -> None:
    """Fall back to data/homeassistant.json {url, token} when the env vars
    are unset (same secrets discipline as every other token file)."""
    if CONFIG.homeassistant_configured:
        return
    try:
        import json
        from pathlib import Path

        cfg = json.loads((Path(CONFIG.data_dir) / "homeassistant.json")
                         .read_text(encoding="utf-8"))
        url, token = str(cfg.get("url") or ""), str(cfg.get("token") or "")
        if url and token and not url.startswith("PASTE_") and not token.startswith("PASTE_"):
            CONFIG.homeassistant_url = str(cfg["url"]).rstrip("/")
            CONFIG.homeassistant_token = str(cfg["token"])
    except Exception:  # noqa: BLE001 - absence/corruption means "not configured", plainly
        return


def status() -> dict[str, Any]:
    _ensure_file_config()
    if not CONFIG.homeassistant_configured:
        return {
            "configured": False,
            "detail": "Home Assistant is not configured. Set JARVIS_HOMEASSISTANT_URL and JARVIS_HOMEASSISTANT_TOKEN in .env (create the token under Profile -> Long-Lived Access Tokens), or put real values in data/homeassistant.json.",
        }
    try:
        data = _request("GET", "/api/")
    except HomeAssistantError as exc:
        return {"configured": True, "reachable": False, "url": CONFIG.homeassistant_url, "detail": str(exc)}
    return {"configured": True, "reachable": True, "url": CONFIG.homeassistant_url,
            "detail": (data or {}).get("message", "Home Assistant API responded.")}


def _base_url() -> str:
    parsed = urlparse(CONFIG.homeassistant_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise HomeAssistantError("JARVIS_HOMEASSISTANT_URL must be a plain http(s) URL without embedded credentials.")
    return CONFIG.homeassistant_url.rstrip("/")


def _request(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    _ensure_file_config()
    if not CONFIG.homeassistant_configured:
        raise HomeAssistantError("Home Assistant is not configured. Set JARVIS_HOMEASSISTANT_URL and JARVIS_HOMEASSISTANT_TOKEN in .env.")
    headers = {"Authorization": f"Bearer {CONFIG.homeassistant_token}", "Content-Type": "application/json"}
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.request(method, f"{_base_url()}{path}", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise HomeAssistantError(f"Home Assistant returned HTTP {resp.status_code}. No state invented.")
            if resp.status_code == 204 or not resp.content:
                return {}
            return resp.json()
    except HomeAssistantError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise HomeAssistantError(f"Could not reach Home Assistant ({exc.__class__.__name__}). Check JARVIS_HOMEASSISTANT_URL.") from exc


def list_entities(domain: str = "", query: str = "", limit: int = 100) -> dict[str, Any]:
    if domain and not NAME_RE.fullmatch(domain.strip().lower()):
        raise HomeAssistantError("Domain filter must be a simple name such as light, sensor or climate.")
    data = _request("GET", "/api/states")
    if not isinstance(data, list):
        raise HomeAssistantError("Home Assistant returned an unexpected states response.")
    entities: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        entity_id = str(item.get("entity_id") or "")
        if domain and not entity_id.startswith(domain.strip().lower() + "."):
            continue
        attrs = item.get("attributes") or {}
        friendly = str(attrs.get("friendly_name") or "")
        if query and query.lower() not in entity_id.lower() and query.lower() not in friendly.lower():
            continue
        entities.append({
            "entity_id": entity_id, "state": item.get("state"),
            "friendly_name": friendly or None,
            "unit": attrs.get("unit_of_measurement"),
            "device_class": attrs.get("device_class"),
            "last_changed": item.get("last_changed"),
        })
    entities.sort(key=lambda e: e["entity_id"])
    return {"configured": True, "count": len(entities), "entities": entities[: max(1, min(limit, 300))]}


def get_entity(entity_id: str) -> dict[str, Any]:
    entity_id = (entity_id or "").strip().lower()
    if not ENTITY_RE.fullmatch(entity_id):
        raise HomeAssistantError("entity_id must look like light.kitchen (domain.name).")
    data = _request("GET", f"/api/states/{quote(entity_id, safe='')}")
    if not isinstance(data, dict):
        raise HomeAssistantError("Home Assistant returned an unexpected state response.")
    return {"entity_id": entity_id, "state": data.get("state"), "attributes": data.get("attributes") or {},
            "last_changed": data.get("last_changed"), "last_updated": data.get("last_updated")}


def list_services(domain: str = "") -> dict[str, Any]:
    if domain and not NAME_RE.fullmatch(domain.strip().lower()):
        raise HomeAssistantError("Domain filter must be a simple name such as light or climate.")
    data = _request("GET", "/api/services")
    services: list[dict[str, Any]] = []
    if isinstance(data, dict):
        for dom, entries in data.items():
            if domain and dom.lower() != domain.strip().lower():
                continue
            if isinstance(entries, dict):
                for service in entries:
                    services.append({"domain": dom, "service": service})
    services.sort(key=lambda s: (s["domain"], s["service"]))
    return {"configured": True, "count": len(services), "services": services[:300]}


def call_service(domain: str, service: str, entity_id: str = "", data: dict[str, Any] | None = None) -> dict[str, Any]:
    domain = (domain or "").strip().lower(); service = (service or "").strip().lower()
    if not NAME_RE.fullmatch(domain) or not NAME_RE.fullmatch(service):
        raise HomeAssistantError("Domain and service must be simple names such as light.turn_on.")
    payload = dict(data or {})
    if entity_id:
        entity_id = entity_id.strip().lower()
        if not ENTITY_RE.fullmatch(entity_id):
            raise HomeAssistantError("entity_id must look like light.kitchen (domain.name).")
        payload["entity_id"] = entity_id
    result = _request("POST", f"/api/services/{quote(domain, safe='')}/{quote(service, safe='')}", payload)
    return {"domain": domain, "service": service, "entity_id": entity_id or None,
            "data": payload, "response_type": type(result).__name__,
            "note": "Home Assistant accepted the service call. Verify the device state with list_home_entities."}
