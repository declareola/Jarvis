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


def _ollama_history(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the provider-neutral history to Ollama's tool message shape."""
    history: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for index, call in enumerate(message["tool_calls"]):
                function = call.get("function") or {}
                calls.append(
                    {
                        "id": call.get("id") or f"call_{index}",
                        "function": {
                            "name": function.get("name", ""),
                            "arguments": function.get("arguments", {}),
                        },
                    }
                )
            history.append(
                {
                    "role": "assistant",
                    "content": message.get("content", ""),
                    "tool_calls": calls,
                }
            )
        elif role == "tool":
            history.append(
                {
                    "role": "tool",
                    "content": message.get("content", ""),
                    "tool_name": message.get("tool_name") or message.get("name") or "unknown",
                }
            )
        else:
            history.append({"role": role, "content": message.get("content", "")})
    return history


def _ollama_stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    payload: dict[str, Any] = {
        "model": CONFIG.model,
        "messages": _ollama_history(messages),
        "stream": True,
        "options": {"temperature": 0.3, "num_ctx": 16384},
    }
    if tools:
        payload["tools"] = tools
    try:
        with httpx.Client(timeout=httpx.Timeout(CONFIG.request_timeout, connect=5.0)) as client:
            with client.stream("POST", f"{CONFIG.ollama_url}/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    # Provider response bodies can contain request data or keys.
                    # Report the status without copying that body into chat/logs.
                    raise LLMError(f"Ollama returned HTTP {resp.status_code}. Check the server and model configuration.")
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
                    raise LLMError(f"Model API returned HTTP {resp.status_code}. Check the hosted model configuration.")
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
