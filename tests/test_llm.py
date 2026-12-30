from __future__ import annotations

import json

import httpx
import pytest

import llm
from config import CONFIG


def _use_mock_transport(monkeypatch, handler):
    real_client = httpx.Client
    transport = httpx.MockTransport(handler)

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(llm.httpx, "Client", factory)


def test_ollama_request_uses_native_tool_history_and_streams_calls(monkeypatch, jarvis_env):
    monkeypatch.setattr(CONFIG, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(CONFIG, "model", "test-model")
    seen = {}

    def handler(request):
        seen["payload"] = json.loads(request.content)
        chunks = [
            {"message": {"content": "Working"}},
            {
                "message": {
                    "tool_calls": [
                        {"function": {"name": "get_projects", "arguments": {"query": "PAIOS"}}}
                    ]
                }
            },
        ]
        return httpx.Response(200, content=("\n".join(json.dumps(chunk) for chunk in chunks) + "\n").encode())

    _use_mock_transport(monkeypatch, handler)
    messages = [
        {"role": "user", "content": "Show projects"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_0",
                    "type": "function",
                    "function": {"name": "get_projects", "arguments": {"query": "PAIOS"}},
                }
            ],
        },
        {
            "role": "tool",
            "name": "get_projects",
            "tool_call_id": "call_0",
            "content": "real result",
        },
    ]

    events = list(llm._ollama_stream(messages, []))

    payload = seen["payload"]
    assistant = payload["messages"][1]
    assert "type" not in assistant["tool_calls"][0]
    assert assistant["tool_calls"][0]["function"]["arguments"] == {"query": "PAIOS"}
    assert payload["messages"][2] == {
        "role": "tool",
        "content": "real result",
        "tool_name": "get_projects",
    }
    assert events[0] == {"type": "delta", "text": "Working"}
    assert events[1]["type"] == "tool_calls"
    assert events[1]["calls"][0]["arguments"] == {"query": "PAIOS"}


def test_provider_error_body_is_not_exposed(monkeypatch, jarvis_env):
    monkeypatch.setattr(CONFIG, "ollama_url", "http://ollama.test")
    _use_mock_transport(
        monkeypatch,
        lambda request: httpx.Response(401, content=b"password=do-not-expose"),
    )
    with pytest.raises(llm.LLMError) as error:
        list(llm._ollama_stream([], []))
    assert "HTTP 401" in str(error.value)
    assert "do-not-expose" not in str(error.value)


def test_openai_stream_accumulates_fragmented_tool_arguments(monkeypatch, jarvis_env):
    monkeypatch.setattr(CONFIG, "llm_base_url", "https://model.test")
    monkeypatch.setattr(CONFIG, "llm_model", "hosted-model")
    monkeypatch.setattr(CONFIG, "llm_api_key", "")

    def sse(delta):
        return "data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\n"

    content = (
        sse({"content": "Hello"})
        + sse(
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_1",
                        "function": {"name": "search_web", "arguments": '{"query":'},
                    }
                ]
            }
        )
        + sse({"tool_calls": [{"index": 0, "function": {"arguments": '"test"}'}}]})
        + "data: [DONE]\n\n"
    ).encode()
    _use_mock_transport(monkeypatch, lambda request: httpx.Response(200, content=content))

    events = list(llm._openai_stream([{"role": "user", "content": "search"}], []))

    assert events[0] == {"type": "delta", "text": "Hello"}
    assert events[-1]["type"] == "tool_calls"
    assert events[-1]["calls"] == [
        {"id": "call_1", "name": "search_web", "arguments": {"query": "test"}}
    ]
