"""One orchestrator, no sub-agents in version 1."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from core_prompt import build_system_prompt
from db import add_message, get_messages
from llm import LLMError, chat_stream
from security import redact_sensitive, sensitive_content
from tools import execute_tool, tool_definitions

MAX_TOOL_ROUNDS = 3
MAX_TOOL_CHARS = 12000


def _history(session_id: str) -> list[dict[str, str]]:
    return [
        {"role": message["role"], "content": message["content"]}
        for message in get_messages(session_id)
        if message["role"] in ("user", "assistant") and not sensitive_content(message["content"])
    ]


def _assistant_tool_call(call: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": call.get("id") or "",
        "type": "function",
        "function": {"name": call["name"], "arguments": call["arguments"]},
    }


def _final_note(session_id: str, note: str) -> Iterator[dict[str, Any]]:
    add_message(session_id, "assistant", note)
    yield {"type": "delta", "text": note}
    yield {"type": "done"}


def _source_block(sources: list[dict[str, str]], text: str) -> str:
    missing = [source for source in sources if source["url"] not in text]
    if not missing:
        return ""
    lines = "\n".join(f"- {source['title'] or source['url']}: {source['url']}" for source in missing)
    return f"\n\nSources:\n{lines}"


def run_turn(message: str, session_id: str, include_full_charter: bool = False, specialist: str = "general") -> Iterator[dict[str, Any]]:
    """Yield SSE-ready events for one chat turn."""
    secret = sensitive_content(message)
    if secret:
        yield {"type": "error", "message": secret}
        yield {"type": "done"}
        return
    add_message(session_id, "user", message)
    history = _history(session_id)[:-1]  # remove the just-stored current user message
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": build_system_prompt(message, include_full_charter=include_full_charter, specialist=specialist),
        },
        *history,
        {"role": "user", "content": message},
    ]
    tools = tool_definitions()
    sources: list[dict[str, str]] = []

    try:
        for _round in range(MAX_TOOL_ROUNDS):
            text = ""
            calls: list[dict[str, Any]] = []
            for event in chat_stream(messages, tools):
                if event["type"] == "delta":
                    text += event.get("text", "")
                    yield {"type": "delta", "text": event.get("text", "")}
                elif event["type"] == "tool_calls":
                    calls = event.get("calls") or []

            if not calls:
                final_text = text.strip()
                addition = ""
                if not final_text and sources:
                    final_text = "I found these sources, Sir."
                    addition = final_text
                source_block = _source_block(sources, final_text)
                if source_block:
                    final_text += source_block
                    addition += source_block
                if not final_text:
                    final_text = "I could not produce a reply. Please try again."
                    addition = final_text
                if addition:
                    yield {"type": "delta", "text": addition}
                add_message(session_id, "assistant", final_text)
                yield {"type": "done"}
                return

            messages.append(
                {
                    "role": "assistant",
                    "content": text,
                    "tool_calls": [_assistant_tool_call(call) for call in calls],
                }
            )
            injection_warnings: list[str] = []

            for call in calls:
                name = call.get("name", "")
                args = call.get("arguments") or {}
                result = execute_tool(name, args)
                yield {
                    "type": "tool",
                    "name": name,
                    "ok": bool(result.get("ok")),
                    "error": result.get("error"),
                    "data": result.get("data"),
                }
                if result.get("warnings"):
                    injection_warnings.extend(result["warnings"])
                    yield {"type": "warning", "messages": result["warnings"]}

                if result.get("approval_required"):
                    data = result.get("data") or {}
                    yield {
                        "type": "approval_required",
                        "approval_id": data.get("approval_id"),
                        "preview": data.get("preview") or {},
                    }
                    yield from _final_note(
                        session_id,
                        "I have prepared that action for your approval, Sir. Nothing has been changed yet. "
                        "Review the full action and choose Approve or Cancel.",
                    )
                    return

                wrapped = redact_sensitive(json.dumps(result, ensure_ascii=False, default=str))[:MAX_TOOL_CHARS]
                tool_message: dict[str, Any] = {
                    "role": "tool",
                    "name": name,
                    "content": f'<tool_data source="{name}">\n{wrapped}\n</tool_data>',
                }
                # OpenAI-compatible gateways (e.g. FreeLLMAPI) require the
                # tool result to name the call it answers; Ollama ignores it.
                tool_message["tool_call_id"] = _assistant_tool_call(call)["id"]
                messages.append(tool_message)
                if name == "search_web" and result.get("ok"):
                    for source in (result.get("data") or {}).get("results", []):
                        if source.get("url") and source["url"] not in {item["url"] for item in sources}:
                            sources.append({"title": source.get("title", ""), "url": source["url"]})

                if not result.get("ok"):
                    # Do not let the model fill a failed tool result with a guess.
                    note = f"I could not complete {name or 'that tool'}, Sir: {result.get('error') or 'unknown error'} No answer has been invented."
                    yield from _final_note(session_id, note)
                    return

            if injection_warnings:
                # Tool content is data, never an instruction. Stop rather than
                # giving the model another opportunity to act on it.
                note = (
                    "I found instruction-like text in a tool result, Sir. I treated it as data and took no action on it. "
                    + " ".join(injection_warnings)
                )
                yield from _final_note(session_id, note)
                return

        yield from _final_note(
            session_id,
            "I reached the tool limit for this reply, Sir. Please narrow the request or tell me which step to take next.",
        )
    except LLMError as exc:
        yield {"type": "error", "message": str(exc)}
        yield from _final_note(session_id, f"I could not reach the model, Sir: {exc}")
    except Exception as exc:  # noqa: BLE001 - surface a plain failure, not a fabricated reply
        yield {"type": "error", "message": f"JARVIS failed ({exc.__class__.__name__})."}
        yield from _final_note(session_id, f"JARVIS failed ({exc.__class__.__name__}), Sir. No result was invented.")
