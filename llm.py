"""Model client for local Ollama or an OpenAI-compatible hosted endpoint."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from config import CONFIG


class LLMError(Exception):
    """Plain, honest failure message for Sir. Never fabricate a reply."""


def _normalise_calls(raw: Any) -> list[dict[str, Any]]:
    calls = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = fn.get("name") or item.get("name")
        args = fn.get("arguments", item.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except json.JSONDecodeError as exc:
                raise LLMError("The model returned invalid tool arguments. Please try again.") from exc
        if not isinstance(args, dict):
            raise LLMError("The model returned tool arguments in an unexpected format.")
        if name:
            calls.append({"id": item.get("id", ""), "name": str(name), "arguments": args})
    return calls


def _ollama_stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    payload: dict[str, Any] = {
        "model": CONFIG.model,
        "messages": messages,
        "stream": True,
        "options": {"temperature": 0.3, "num_ctx": 16384},
    }
    if tools:
        payload["tools"] = tools
    try:
        with httpx.Client(timeout=httpx.Timeout(CONFIG.request_timeout, connect=5.0)) as client:
            with client.stream("POST", f"{CONFIG.ollama_url}/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")[:500]
                    raise LLMError(f"Ollama returned {resp.status_code}: {body}")
                for line in resp.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise LLMError("Ollama returned an invalid streaming response.") from exc
                    msg = chunk.get("message") or {}
                    if msg.get("content"):
                        yield {"type": "delta", "text": msg["content"]}
                    if msg.get("tool_calls"):
                        calls = _normalise_calls(msg["tool_calls"])
                        if calls:
                            yield {"type": "tool_calls", "calls": calls}
                    if chunk.get("error"):
                        raise LLMError(f"Ollama error: {chunk['error']}")
    except LLMError:
        raise
    except httpx.HTTPError as exc:
        raise LLMError(
            f"Cannot reach Ollama at {CONFIG.ollama_url} ({exc.__class__.__name__}). "
            "Start Ollama and pull the model, or configure JARVIS_LLM_BASE_URL for a hosted model."
        ) from exc
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMError(f"Ollama returned an unexpected response ({exc.__class__.__name__}).") from exc


def _openai_stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    payload: dict[str, Any] = {
        "model": CONFIG.active_model,
        "messages": messages,
        "stream": True,
        "temperature": 0.3,
    }
    if tools:
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool["function"]["name"],
                    "description": tool["function"]["description"],
                    "parameters": tool["function"]["parameters"],
                },
            }
            for tool in tools
        ]
    headers = {"Content-Type": "application/json"}
    if CONFIG.llm_api_key:
        headers["Authorization"] = f"Bearer {CONFIG.llm_api_key}"
    accumulated: dict[int, dict[str, Any]] = {}
    try:
        with httpx.Client(timeout=httpx.Timeout(CONFIG.request_timeout, connect=5.0)) as client:
            with client.stream(
                "POST", f"{CONFIG.llm_base_url}/chat/completions", json=payload, headers=headers
            ) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")
                    raise LLMError(f"Model API returned {resp.status_code}: {body[:500]}")
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    if not data:
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise LLMError("The model API returned an invalid streaming response.") from exc
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        yield {"type": "delta", "text": delta["content"]}
                    for tool_call in delta.get("tool_calls") or []:
                        index = tool_call.get("index", 0)
                        entry = accumulated.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        entry["id"] = tool_call.get("id") or entry["id"]
                        fn = tool_call.get("function") or {}
                        entry["name"] += fn.get("name") or ""
                        entry["arguments"] += fn.get("arguments") or ""
    except LLMError:
        raise
    except httpx.HTTPError as exc:
        raise LLMError(f"Cannot reach model API ({exc.__class__.__name__}). Check JARVIS_LLM_BASE_URL.") from exc
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMError(f"Model API returned an unexpected response ({exc.__class__.__name__}).") from exc

    calls = []
    for entry in accumulated.values():
        try:
            args = json.loads(entry["arguments"] or "{}")
        except json.JSONDecodeError as exc:
            raise LLMError("The model returned invalid tool arguments.") from exc
        if not isinstance(args, dict):
            raise LLMError("The model returned tool arguments in an unexpected format.")
        if entry["name"]:
            calls.append({"id": entry["id"], "name": entry["name"], "arguments": args})
    if calls:
        yield {"type": "tool_calls", "calls": calls}


def chat_stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Iterator[dict[str, Any]]:
    if CONFIG.llm_base_url:
        yield from _openai_stream(messages, tools or [])
    else:
        yield from _ollama_stream(messages, tools or [])


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts with the configured provider (Ollama /api/embed or an
    OpenAI-compatible /embeddings endpoint). Raises LLMError plainly."""
    if not texts:
        return []
    try:
        if CONFIG.llm_base_url:
            headers = {"Content-Type": "application/json"}
            if CONFIG.llm_api_key:
                headers["Authorization"] = f"Bearer {CONFIG.llm_api_key}"
            with httpx.Client(timeout=httpx.Timeout(CONFIG.request_timeout, connect=5.0)) as client:
                resp = client.post(
                    f"{CONFIG.llm_base_url}/embeddings",
                    json={"model": CONFIG.embed_model, "input": texts},
                    headers=headers,
                )
                if resp.status_code >= 400:
                    raise LLMError(
                        f"Embedding endpoint returned {resp.status_code}. Pull the embedding model "
                        f"({CONFIG.embed_model}) or check JARVIS_EMBED_MODEL."
                    )
                rows = sorted((resp.json() or {}).get("data") or [], key=lambda row: row.get("index", 0))
                vectors = [row.get("embedding") for row in rows]
        else:
            with httpx.Client(timeout=httpx.Timeout(CONFIG.request_timeout, connect=5.0)) as client:
                resp = client.post(
                    f"{CONFIG.ollama_url}/api/embed",
                    json={"model": CONFIG.embed_model, "input": texts},
                )
                if resp.status_code >= 400:
                    raise LLMError(
                        f"Ollama embeddings returned {resp.status_code}. Pull the embedding model "
                        f"once: ollama pull {CONFIG.embed_model}."
                    )
                vectors = (resp.json() or {}).get("embeddings") or []
    except LLMError:
        raise
    except httpx.HTTPError as exc:
        raise LLMError(f"Embedding endpoint unreachable ({exc.__class__.__name__}).") from exc
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMError("Embedding endpoint returned an unexpected response.") from exc
    if len(vectors) != len(texts) or any(not isinstance(vector, list) or not vector for vector in vectors):
        raise LLMError("Embedding endpoint returned an unexpected number of vectors.")
    return [[float(value) for value in vector] for vector in vectors]


def describe_image(image_b64: str, mime: str, prompt: str) -> str:
    """Ask the configured vision-capable model to describe an image.

    OpenAI-compatible gateways receive an image_url data URI (routers such as
    FreeLLMAPI route these to vision-capable models); Ollama receives the
    base64 payload directly (needs a vision model such as llama3.2-vision).
    Raises LLMError plainly on any failure; never invents a description.
    """
    try:
        if CONFIG.llm_base_url:
            headers = {"Content-Type": "application/json"}
            if CONFIG.llm_api_key:
                headers["Authorization"] = f"Bearer {CONFIG.llm_api_key}"
            payload = {
                "model": CONFIG.active_model,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
                    ],
                }],
                "stream": False,
                "temperature": 0.3,
            }
            with httpx.Client(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
                resp = client.post(f"{CONFIG.llm_base_url}/chat/completions", json=payload, headers=headers)
                if resp.status_code >= 400:
                    raise LLMError(
                        f"Vision request failed ({resp.status_code}). Use a vision-capable model "
                        "in this gateway, or configure a local vision model in Ollama."
                    )
                data = resp.json()
            choices = data.get("choices") or []
            text = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
        else:
            with httpx.Client(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
                resp = client.post(
                    f"{CONFIG.ollama_url}/api/chat",
                    json={
                        "model": CONFIG.active_model,
                        "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
                        "stream": False,
                        "options": {"temperature": 0.3},
                    },
                )
                if resp.status_code >= 400:
                    raise LLMError(
                        f"Ollama vision request failed ({resp.status_code}). Pull a vision model "
                        "such as llama3.2-vision, or use an OpenAI-compatible gateway."
                    )
                text = ((resp.json() or {}).get("message") or {}).get("content") or ""
    except LLMError:
        raise
    except httpx.HTTPError as exc:
        raise LLMError(f"Vision endpoint unreachable ({exc.__class__.__name__}).") from exc
    except (ValueError, TypeError, AttributeError, IndexError, KeyError) as exc:
        raise LLMError("Vision endpoint returned an unexpected response.") from exc
    cleaned = str(text).strip()
    if not cleaned:
        raise LLMError("The vision model returned no description.")
    return cleaned
