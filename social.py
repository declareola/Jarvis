"""Social platforms connector: LinkedIn, X, Facebook/Instagram (Meta),
YouTube and TikTok — CRUD over their official APIs.

Honesty first: every platform requires Sir's own developer app + a
one-time OAuth sign-in (their security model; some — TikTok posting,
Meta public posting, LinkedIn programs — additionally require platform
app review/audit, which no software can shortcut). What this module
automates: credential/token state detection (placeholders never read as
configured), token refresh, and every API call below. Reads are L1;
creates/updates/deletes/uploads are approval-gated L3 tools.

Credentials/tokens live ONLY in data/*_client.json / *_token.json (0600,
gitignored) or env vars — never in the database, Git, logs, or tool
arguments. Page access tokens fetched internally are never returned.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import appsync


class SocialError(Exception):
    pass


GRAPH_VERSION = "v21.0"
YOUTUBE_BASE = "https://www.googleapis.com/youtube/v3"

PLATFORMS: dict[str, dict[str, Any]] = {
    "linkedin": {
        "label": "LinkedIn",
        "env_prefix": "LINKEDIN",
        "redirect_uri": "http://127.0.0.1:8768/callback",
        "connect_script": "connect_linkedin.py",
        "auth_url": "https://www.linkedin.com/oauth/v2/authorization",
        "token_url": "https://www.linkedin.com/oauth/v2/accessToken",
        "scopes": ["openid", "profile", "w_member_social"],
        "steps": [
            "linkedin.com/developers/apps -> Create app (name it e.g. Jarvis).",
            "Auth tab: redirect URL http://127.0.0.1:8768/callback ; copy Client ID + Primary Client Secret.",
            "Products tab: request the needed products (e.g. Share on LinkedIn / Sign In) — "
            "posting may require LinkedIn program approval.",
            "Save credentials into data/linkedin_client.json, then run scripts/connect_linkedin.py.",
        ],
    },
    "x": {
        "label": "X (Twitter)",
        "env_prefix": "X",
        "redirect_uri": "http://127.0.0.1:8769/callback",
        "connect_script": "connect_x.py",
        "auth_url": "https://x.com/i/oauth2/authorize",
        "token_url": "https://api.x.com/2/oauth2/token",
        "scopes": ["tweet.read", "tweet.write", "users.read", "offline.access"],
        "steps": [
            "developer.x.com -> Project/App -> App permissions: Read and Write; "
            "OAuth 2.0 redirect URI http://127.0.0.1:8769/callback.",
            "Copy Client ID + Client Secret (X API access tiers/fees are set by X).",
            "Save into data/x_client.json, then run scripts/connect_x.py.",
        ],
    },
    "meta": {
        "label": "Facebook / Instagram",
        "env_prefix": "META",
        "redirect_uri": "http://127.0.0.1:8770/callback",
        "connect_script": "connect_meta.py",
        "auth_url": "https://www.facebook.com/v21.0/dialog/oauth",
        "token_url": f"https://graph.facebook.com/{GRAPH_VERSION}/oauth/access_token",
        "scopes": ["pages_show_list", "pages_read_engagement", "pages_manage_posts",
                   "instagram_basic", "instagram_content_publish"],
        "steps": [
            "developers.facebook.com -> Create App -> Connect -> copy App ID + App Secret.",
            "Settings -> Basic: add redirect URI http://127.0.0.1:8770/callback.",
            "For Instagram publishing: link an Instagram Business/Creator account to a Facebook Page.",
            "Public posting may require Meta App Review; sandbox mode works for Sir's own assets.",
            "Save into data/meta_client.json, then run scripts/connect_meta.py.",
        ],
    },
    "youtube": {
        "label": "YouTube",
        "env_prefix": "YOUTUBE",
        "redirect_uri": "http://127.0.0.1:8771/oauth2callback",
        "connect_script": "connect_youtube.py",
        "auth_url": appsync.GOOGLE_AUTH_URL,
        "token_url": appsync.GOOGLE_TOKEN_URL,
        "scopes": ["https://www.googleapis.com/auth/youtube.readonly",
                   "https://www.googleapis.com/auth/youtube.upload",
                   "https://www.googleapis.com/auth/youtube.force-ssl"],
        "steps": [
            "Re-use the Google project from docs/APP_INTEGRATIONS.md (credentials in "
            "data/google_client.json are picked up automatically), or use data/youtube_client.json.",
            "Enable 'YouTube Data API v3' for the project in the Google console.",
            "Run scripts/connect_youtube.py and sign in with the channel-owning Google account.",
        ],
    },
    "tiktok": {
        "label": "TikTok",
        "env_prefix": "TIKTOK",
        "redirect_uri": "http://127.0.0.1:8772/callback",
        "connect_script": "connect_tiktok.py",
        "auth_url": "https://www.tiktok.com/v2/auth/authorize/",
        "token_url": "https://open.tiktokapis.com/v1/oauth/token/",
        "scopes": ["user.info.basic", "video.publish"],
        "steps": [
            "developers.tiktok.com -> Create app; add Login Kit + Content Posting API products.",
            "Redirect URI: http://127.0.0.1:8772/callback ; copy client_key + client_secret.",
            "Posting beyond sandbox requires TikTok app audit — JARVIS will surface TikTok's own errors plainly.",
            "Save into data/tiktok_client.json, then run scripts/connect_tiktok.py.",
        ],
    },
}


def _is_placeholder(value: str) -> bool:
    return not value or str(value).startswith("PASTE_")


def load_client(platform: str) -> tuple[str, str, str]:
    spec = PLATFORMS[platform]
    prefix = spec["env_prefix"]
    env_id = (os.environ.get(f"{prefix}_CLIENT_ID") or "").strip()
    env_secret = (os.environ.get(f"{prefix}_CLIENT_SECRET") or "").strip()
    if platform == "tiktok":
        env_id = env_id or (os.environ.get("TIKTOK_CLIENT_KEY") or "").strip()
    if env_id and env_secret and not _is_placeholder(env_id):
        return env_id, env_secret, "environment"
    files = [f"{platform}_client.json"]
    if platform == "youtube":
        files.append("google_client.json")  # shared Google project credentials
    for name in files:
        cfg = appsync._load_json(appsync._data_file(name))  # noqa: SLF001 - same codebase
        cid = str(cfg.get("client_id") or cfg.get("client_key") or "").strip()
        secret = str(cfg.get("client_secret") or "").strip()
        if cid and secret and not _is_placeholder(cid) and not _is_placeholder(secret):
            return cid, secret, str(appsync._data_file(name))
    return "", "", "none"


def _http(method, url, headers=None, form=None, json_body=None, timeout=30.0):
    try:
        return appsync._http_json(method, url, headers=headers, form=form,
                                  json_body=json_body, timeout=timeout)
    except appsync.AppSyncError as exc:
        raise SocialError(str(exc)) from exc


def _http_raw(method: str, url: str, headers: dict[str, str],
              body: bytes, timeout: float = 120.0) -> tuple[int, dict[str, str], bytes]:
    """Bytes-level seam (uploads): (status, headers, body). Stubbed in tests."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        return int(exc.code), hdrs, (exc.read() or b"")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SocialError(f"Could not reach {urllib.parse.urlparse(url).hostname} "
                          f"({exc.__class__.__name__}).") from exc


def _token_file(platform: str) -> dict[str, Any]:
    return appsync._load_token(platform)  # noqa: SLF001


def _save_token(platform: str, token: dict[str, Any]) -> dict[str, Any]:
    return appsync.save_token(platform, token)  # noqa: SLF001


def _basic_header(client_id: str, secret: str) -> dict[str, str]:
    raw = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    return {"Authorization": f"Basic {raw}"}


def _refresh(platform: str, client_id: str, client_secret: str, refresh_token: str) -> dict[str, Any]:
    spec = PLATFORMS[platform]
    if platform == "x":
        return _http("POST", spec["token_url"], headers=_basic_header(client_id, client_secret),
                     form={"grant_type": "refresh_token", "refresh_token": refresh_token})
    if platform == "meta":
        params = urllib.parse.urlencode({
            "grant_type": "fb_exchange_token", "client_id": client_id,
            "client_secret": client_secret, "fb_exchange_token": refresh_token})
        return _http("GET", f"{spec['token_url']}?{params}")
    if platform == "tiktok":
        return _http("POST", spec["token_url"], form={
            "client_key": client_id, "client_secret": client_secret,
            "grant_type": "refresh_token", "refresh_token": refresh_token})
    return _http("POST", spec["token_url"], form={
        "grant_type": "refresh_token", "refresh_token": refresh_token,
        "client_id": client_id, "client_secret": client_secret})


def _access_token(platform: str) -> str:
    token = _token_file(platform)
    if not token.get("access_token"):
        script = PLATFORMS[platform]["connect_script"]
        raise SocialError(
            f"{PLATFORMS[platform]['label']} not authorised yet. One-time step: "
            f"python scripts/{script} (docs/SOCIAL.md).")
    if int(token.get("expires_at") or 0) - time.time() > 60:
        return str(token["access_token"])
    client_id, client_secret, _src = load_client(platform)
    if not client_id or not token.get("refresh_token"):
        script = PLATFORMS[platform]["connect_script"]
        raise SocialError(
            f"{PLATFORMS[platform]['label']} token expired and cannot be refreshed "
            f"(missing credentials/refresh token). Re-run scripts/{script}.")
    refreshed = _refresh(platform, client_id, client_secret, str(token["refresh_token"]))
    return _save_token(platform, refreshed)["access_token"]


def _headers(platform: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    hdrs = {"Authorization": f"Bearer {_access_token(platform)}"}
    if platform == "linkedin":
        hdrs["X-Restli-Protocol-Version"] = "2.0.0"
    hdrs.update(extra or {})
    return hdrs


# ---- OAuth: URL building + code exchange (used by connect scripts) ----

def pkce_pair_for(platform: str) -> tuple[str, str]:
    """(verifier, challenge) for PKCE-capable platforms; ('', '') otherwise."""
    if platform in ("x", "linkedin", "youtube"):
        return appsync.pkce_pair()
    return "", ""

def build_auth_url(platform: str, client_id: str, state: str = "",
                   code_challenge: str = "") -> str:
    spec = PLATFORMS[platform]
    if platform == "tiktok":
        params = {"client_key": client_id, "response_type": "code",
                  "scope": ",".join(spec["scopes"]), "redirect_uri": spec["redirect_uri"]}
        if state:
            params["state"] = state
        return spec["auth_url"] + "?" + urllib.parse.urlencode(params)
    if platform == "meta":
        params = {"client_id": client_id, "redirect_uri": spec["redirect_uri"],
                  "response_type": "code", "scope": ",".join(spec["scopes"])}
    elif platform == "youtube":
        params = {"client_id": client_id, "redirect_uri": spec["redirect_uri"],
                  "response_type": "code", "access_type": "offline", "prompt": "consent",
                  "scope": " ".join(spec["scopes"])}
    elif platform == "x":
        params = {"response_type": "code", "client_id": client_id,
                  "redirect_uri": spec["redirect_uri"], "scope": " ".join(spec["scopes"]),
                  "state": state, "code_challenge": code_challenge,
                  "code_challenge_method": "S256"}
        return spec["auth_url"] + "?" + urllib.parse.urlencode(params)
    else:  # linkedin
        params = {"response_type": "code", "client_id": client_id,
                  "redirect_uri": spec["redirect_uri"], "scope": " ".join(spec["scopes"])}
    if state:
        params["state"] = state
    if code_challenge and platform in ("linkedin", "youtube"):
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return spec["auth_url"] + "?" + urllib.parse.urlencode(params)


def exchange_code(platform: str, code: str, code_verifier: str = "") -> dict[str, Any]:
    client_id, client_secret, _src = load_client(platform)
    if not client_id:
        raise SocialError(
            f"No {PLATFORMS[platform]['label']} client credentials found. Place them in "
            f"data/{platform}_client.json first (steps in docs/SOCIAL.md).")
    spec = PLATFORMS[platform]
    if platform == "meta":
        params = urllib.parse.urlencode({
            "client_id": client_id, "client_secret": client_secret,
            "redirect_uri": spec["redirect_uri"], "code": code})
        data = _http("GET", f"{spec['token_url']}?{params}")
        return _save_token(platform, data)
    form: dict[str, str] = {"grant_type": "authorization_code", "code": code}
    if platform == "tiktok":
        form.update({"client_key": client_id, "client_secret": client_secret,
                     "redirect_uri": spec["redirect_uri"]})
    elif platform == "x":
        form.update({"client_id": client_id, "redirect_uri": spec["redirect_uri"],
                     "code_verifier": code_verifier})
        data = _http("POST", spec["token_url"],
                     headers=_basic_header(client_id, client_secret), form=form)
        return _save_token(platform, data)
    else:
        form.update({"client_id": client_id, "client_secret": client_secret,
                     "redirect_uri": spec["redirect_uri"]})
        if code_verifier:
            form["code_verifier"] = code_verifier
    return _save_token(platform, _http("POST", spec["token_url"], form=form))


# ---- Status ----

def platform_status(platform: str) -> dict[str, Any]:
    spec = PLATFORMS[platform]
    client_id, _secret, source = load_client(platform)
    token = _token_file(platform)
    authorised = bool(token.get("access_token"))
    return {
        "platform": platform, "label": spec["label"],
        "client_configured": bool(client_id), "client_source": source,
        "authorised": authorised,
        "detail": (f"{spec['label']} authorised — JARVIS can use the granted scopes."
                   if authorised else
                   f"{spec['label']} not authorised yet — one-time steps below (docs/SOCIAL.md)."),
        "steps": spec["steps"],
    }


def social_status() -> dict[str, Any]:
    platforms = [platform_status(name) for name in PLATFORMS]
    return {"platforms": platforms,
            "connected": sum(1 for p in platforms if p["authorised"]),
            "clients_configured": sum(1 for p in platforms if p["client_configured"]),
            "rule": "Platform developer-app approval (where required) is the platform's, "
                    "not JARVIS's to shortcut; connectors are ready and fail plainly with "
                    "the platform's own error."}


# ---- LinkedIn ----

def linkedin_profile() -> dict[str, Any]:
    data = _http("GET", "https://api.linkedin.com/v2/me", headers=_headers("linkedin"))
    return {"platform": "linkedin", "id": data.get("id"),
            "name": " ".join(x for x in (data.get("localizedFirstName"),
                                         data.get("localizedLastName")) if x) or None}


def linkedin_my_posts(limit: int = 10) -> dict[str, Any]:
    me = linkedin_profile()
    author = f"urn:li:person:{me['id']}"
    params = urllib.parse.urlencode({"q": "authors", "authors": f"List({author})",
                                     "count": max(1, min(int(limit or 10), 100))})
    data = _http("GET", f"https://api.linkedin.com/v2/ugcPosts?{params}",
                 headers=_headers("linkedin"))
    elements = data.get("elements") or []
    return {"platform": "linkedin", "count": len(elements),
            "posts": [{"id": p.get("id"), "created": p.get("createdTime"),
                       "lifecycle": p.get("lifecycleState")} for p in elements]}


def linkedin_post_create(text: str) -> dict[str, Any]:
    if not str(text or "").strip():
        raise SocialError("Post text is empty.")
    me = linkedin_profile()
    body = {
        "author": f"urn:li:person:{me['id']}", "lifecycleState": "PUBLISHED",
        "specificContent": {"com.openshare": {
            "shareCommentary": {"text": str(text)[:3000]},
            "shareMediaCategory": "NONE"}}}
    data = _http("POST", "https://api.linkedin.com/v2/ugcPosts",
                 headers=_headers("linkedin"), json_body=body)
    return {"platform": "linkedin", "post_id": data.get("id"),
            "note": "LinkedIn accepted the post (subject to its program approvals)."}


def linkedin_post_delete(post_id: str) -> dict[str, Any]:
    pid = str(post_id or "").strip()
    if "/" in pid:
        pid = pid.rstrip("/").split("/")[-1]
    params = urllib.parse.quote(pid, safe="")
    _http("DELETE", f"https://api.linkedin.com/v2/ugcPosts/{params}", headers=_headers("linkedin"))
    return {"platform": "linkedin", "deleted": pid}


# ---- X (Twitter) ----

def x_profile() -> dict[str, Any]:
    data = _http("GET", "https://api.x.com/2/users/me", headers=_headers("x"))
    user = data.get("data") or {}
    return {"platform": "x", "id": user.get("id"), "username": user.get("username"),
            "name": user.get("name")}


def x_my_tweets(limit: int = 10) -> dict[str, Any]:
    me = x_profile()
    params = urllib.parse.urlencode({"max_results": max(5, min(int(limit or 10), 100)),
                                     "tweet.fields": "created_at,public_metrics"})
    data = _http("GET", f"https://api.x.com/2/users/{me['id']}/tweets?{params}",
                 headers=_headers("x"))
    tweets = [{"id": t.get("id"), "text": (t.get("text") or "")[:280],
               "created_at": t.get("created_at")} for t in (data.get("data") or [])]
    return {"platform": "x", "count": len(tweets), "tweets": tweets}


def x_post_create(text: str) -> dict[str, Any]:
    text = str(text or "")
    if not text.strip():
        raise SocialError("Post text is empty.")
    if len(text) > 280:
        raise SocialError("X posts are capped at 280 characters here — shorten the text.")
    data = _http("POST", "https://api.x.com/2/tweets", headers=_headers("x"),
                 json_body={"text": text})
    return {"platform": "x", "tweet_id": (data.get("data") or {}).get("id")}


def x_post_delete(tweet_id: str) -> dict[str, Any]:
    tid = urllib.parse.quote(str(tweet_id or "").strip(), safe="")
    if not tid:
        raise SocialError("tweet_id is required.")
    data = _http("DELETE", f"https://api.x.com/2/tweets/{tid}", headers=_headers("x"))
    return {"platform": "x", "deleted": tid, "result": data.get("data")}


# ---- Meta: Facebook Pages + Instagram ----

def _graph(platform_path: str, method: str = "GET", form=None, json_body=None) -> dict[str, Any]:
    return _http(method, f"https://graph.facebook.com/{GRAPH_VERSION}{platform_path}",
                 headers=_headers("meta"), form=form, json_body=json_body)


def meta_pages() -> dict[str, Any]:
    """Page list with tokens STRIPPED — page access tokens never leave the
    internal fetch that needs them."""
    data = _graph("/me/accounts?fields=id,name")
    pages = [{"id": p.get("id"), "name": p.get("name")} for p in (data.get("data") or [])]
    return {"platform": "meta", "count": len(pages), "pages": pages,
            "note": "Page access tokens are used internally and never returned."}


def _page_token(page_id: str) -> str:
    data = _graph("/me/accounts?fields=id,name,access_token")
    for page in data.get("data") or []:
        if str(page.get("id")) == str(page_id):
            token = str(page.get("access_token") or "")
            if token:
                return token
    raise SocialError(f"Page {page_id} not found among authorised pages (see meta_pages).")


def fb_page_post_create(page_id: str, message: str, link: str = "") -> dict[str, Any]:
    if not str(message or "").strip():
        raise SocialError("Post message is empty.")
    form = {"message": str(message), "access_token": _page_token(page_id)}
    if link:
        form["link"] = link
    data = _graph(f"/{urllib.parse.quote(str(page_id), safe='')}/feed",
                  method="POST", form=form)
    return {"platform": "facebook", "page_id": str(page_id), "post_id": data.get("id")}


def ig_publish(image_url: str, caption: str = "", page_id: str = "") -> dict[str, Any]:
    if not str(image_url or "").startswith("https://"):
        raise SocialError("Instagram publishing needs a public https image_url (Meta fetches it).")
    token = ""
    ig_id = ""
    if page_id:
        token = _page_token(page_id)
        info = _graph(f"/{urllib.parse.quote(str(page_id), safe='')}?fields=instagram_business_account")
        ig_id = str(((info.get("instagram_business_account") or {}).get("id")) or "")
    if not ig_id:  # discover first linked IG account
        pages = (_graph("/me/accounts?fields=id,name,access_token").get("data") or [])
        for page in pages:
            token = str(page.get("access_token") or "")
            info = _graph(f"/{page.get('id')}?fields=instagram_business_account")
            ig_id = str(((info.get("instagram_business_account") or {}).get("id")) or "")
            if ig_id:
                break
    if not ig_id or not token:
        raise SocialError("No Instagram Business/Creator account linked to an authorised "
                          "Facebook Page was found. Link one in Meta Business settings first.")
    created = _graph(f"/{ig_id}/media", method="POST",
                     form={"image_url": image_url, "caption": caption or "",
                           "access_token": token})
    creation_id = created.get("id")
    if not creation_id:
        raise SocialError(f"Instagram media container creation returned no id: {str(created)[:200]}")
    published = _graph(f"/{ig_id}/media_publish", method="POST",
                       form={"creation_id": creation_id, "access_token": token})
    return {"platform": "instagram", "media_id": published.get("id"),
            "creation_id": creation_id}


# ---- YouTube ----

def _yt(path: str, method: str = "GET", json_body=None) -> dict[str, Any]:
    return _http(method, f"{YOUTUBE_BASE}{path}", headers=_headers("youtube"),
                 json_body=json_body)


def youtube_me() -> dict[str, Any]:
    data = _yt("/channels?part=snippet,statistics&mine=true")
    items = data.get("items") or []
    if not items:
        raise SocialError("No YouTube channel found for this account (mine=true returned empty).")
    ch = items[0]
    return {"platform": "youtube", "channel_id": ch.get("id"),
            "title": (ch.get("snippet") or {}).get("title"),
            "subscribers": (ch.get("statistics") or {}).get("subscriberCount")}


def youtube_my_videos(limit: int = 10) -> dict[str, Any]:
    data = _yt("/channels?part=contentDetails&mine=true")
    items = data.get("items") or []
    if not items:
        raise SocialError("No YouTube channel found for this account (mine=true returned empty).")
    uploads = (((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {})
               .get("uploads") or "")
    params = urllib.parse.urlencode({"part": "snippet,contentDetails", "playlistId": uploads,
                                     "maxResults": max(1, min(int(limit or 10), 50))})
    listing = _yt(f"/playlistItems?{params}")
    videos = [{"video_id": (i.get("contentDetails") or {}).get("videoId"),
               "title": (i.get("snippet") or {}).get("title"),
               "published_at": (i.get("snippet") or {}).get("publishedAt")}
              for i in (listing.get("items") or [])]
    return {"platform": "youtube", "count": len(videos), "videos": videos}


def _yt_video_snippet(video_id: str) -> dict[str, Any]:
    data = _yt(f"/videos?part=snippet&id={urllib.parse.quote(str(video_id), safe='')}")
    items = data.get("items") or []
    if not items:
        raise SocialError(f"Video {video_id} not found.")
    return items[0].get("snippet") or {}


def youtube_update_video(video_id: str, title: str | None = None,
                         description: str | None = None) -> dict[str, Any]:
    snippet = dict(_yt_video_snippet(video_id))
    if title:
        snippet["title"] = title
    if description is not None:
        snippet["description"] = description
    data = _yt("/videos?part=snippet", method="PUT",
               json_body={"id": video_id, "snippet": snippet})
    return {"platform": "youtube", "video_id": video_id,
            "title": (data.get("snippet") or {}).get("title")}


def youtube_delete_video(video_id: str) -> dict[str, Any]:
    params = urllib.parse.urlencode({"id": video_id})
    _yt(f"/videos?{params}", method="DELETE")
    return {"platform": "youtube", "deleted": video_id}


def _approved_file(path_value: str) -> Path:
    from config import CONFIG

    candidate = Path(str(path_value or "")).expanduser()
    if not candidate.is_absolute():
        candidate = (Path.cwd() / candidate)
    resolved = candidate.resolve()
    roots = [Path(p).resolve() for p in CONFIG.approved_dirs] + [Path(CONFIG.data_dir).resolve()]
    if not any(resolved == root or str(resolved).startswith(str(root) + os.sep) for root in roots):
        raise SocialError("Refusing files outside approved folders (JARVIS_APPROVED_DIRS) and data/.")
    if not resolved.is_file():
        raise SocialError(f"File not found: {resolved}")
    return resolved


def youtube_upload(file_path: str, title: str, description: str = "",
                   privacy: str = "private") -> dict[str, Any]:
    if privacy not in ("private", "unlisted", "public"):
        raise SocialError("privacy must be private, unlisted or public (default private).")
    path = _approved_file(file_path)
    size = path.stat().st_size
    if size > 512 * 1024 * 1024:
        raise SocialError("Uploads over 512MB are refused by JARVIS's safety cap.")
    metadata = {"snippet": {"title": str(title)[:100], "description": str(description),
                            "categoryId": "22"},
                "status": {"privacyStatus": privacy}}
    params = urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet"})
    status, headers, body = _http_raw(
        "POST", f"https://www.googleapis.com/upload/youtube/v3/videos?{params}",
        {"Authorization": f"Bearer {_access_token('youtube')}",
         "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Length": str(size),
         "X-Upload-Content-Type": mimetypes.guess_type(str(path))[0] or "video/*"},
        json.dumps(metadata).encode("utf-8"))
    location = headers.get("location") or headers.get("Location") or ""
    if status not in (200, 308) or not location:
        raise SocialError(f"YouTube resumable initiation refused (HTTP {status}): "
                          f"{body[:200]!r}. Nothing uploaded.")
    with open(path, "rb") as fh:
        data_bytes = fh.read()
    put_status, _hdrs, put_body = _http_raw(
        "PUT", location,
        {"Content-Type": mimetypes.guess_type(str(path))[0] or "video/*",
         "Content-Length": str(len(data_bytes))},
        data_bytes)
    if put_status not in (200, 201):
        raise SocialError(f"YouTube upload transfer failed (HTTP {put_status}).")
    try:
        parsed = json.loads(put_body.decode("utf-8", "replace") or "{}")
    except ValueError:
        parsed = {}
    return {"platform": "youtube", "video_id": parsed.get("id"),
            "privacy": privacy, "bytes": size,
            "note": "Upload complete; YouTube processing may take a while before playback."}


# ---- TikTok ----

def tiktok_profile() -> dict[str, Any]:
    params = urllib.parse.urlencode({"fields": "display_name,avatar_url,open_id"})
    data = _http("GET", f"https://open.tiktokapis.com/v2/user/info/?{params}",
                 headers=_headers("tiktok"))
    user = data.get("data") or {}
    return {"platform": "tiktok", "display_name": user.get("display_name"),
            "open_id": user.get("open_id")}


def tiktok_publish(file_path: str, title: str) -> dict[str, Any]:
    path = _approved_file(file_path)
    size = path.stat().st_size
    info = _http("POST", "https://open.tiktokapis.com/v2/post/publish/creator_info/query/",
                 headers=_headers("tiktok"), json_body={})
    options = ((info.get("data") or {}).get("privacy_level_options") or [])
    privacy = options[0] if options else "SELF_ONLY"
    init_body = {
        "post_info": {"title": str(title)[:2200], "privacy_level": privacy,
                      "disable_comment": False, "disable_duet": False, "disable_stitch": False},
        "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                        "chunk_size": size, "total_chunk_count": 1}}
    init = _http("POST", "https://open.tiktokapis.com/v2/post/publish/video/init/",
                 headers=_headers("tiktok"), json_body=init_body)
    data = init.get("data") or {}
    upload_url = data.get("upload_url") or ""
    publish_id = data.get("publish_id") or ""
    if not upload_url:
        raise SocialError("TikTok publish init returned no upload_url — the app likely "
                          "needs TikTok's Content Posting audit. TikTok said: "
                          f"{str(init)[:200]}")
    with open(path, "rb") as fh:
        blob = fh.read()
    status, _h, body = _http_raw("PUT", upload_url,
                                 {"Content-Type": "video/mp4",
                                  "Content-Length": str(len(blob))}, blob)
    if status not in (200, 201, 206):
        raise SocialError(f"TikTok video transfer failed (HTTP {status}): {body[:150]!r}.")
    return {"platform": "tiktok", "publish_id": publish_id, "privacy_level": privacy,
            "note": "TikTok processes asynchronously; check the app for final status."}
