"""FreeLLMAPI wiring: JARVIS talks to a local OpenAI-compatible gateway.

A tiny stub server speaks the exact streaming shape FreeLLMAPI/OpenAI use
(content deltas, split tool_calls deltas, an empty-choices usage chunk,
[DONE]) so the client path is tested end to end without any real provider.
"""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import llm
import orchestrator
from config import CONFIG
from main import app

captured: dict = {}


class StubGateway(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass

    def do_GET(self):
        if self.path.startswith("/v1/models"):
            body = json.dumps({"data": [{"id": "auto"}, {"id": "m1"}, {"id": "m2"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        captured["path"] = self.path
        captured["body"] = json.loads(self.rfile.read(length) or b"{}")
        chunks = [
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_9", "function": {"name": "get_projects", "arguments": ""}}
            ]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": "{\"query\": \"web\"}"}}
            ]}}]},
            {"choices": [], "usage": {"total_tokens": 12}},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


def _start_stub() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubGateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


def test_gateway_defaults_to_auto_model(monkeypatch):
    monkeypatch.setattr(CONFIG, "llm_base_url", "http://127.0.0.1:3001/v1")
    monkeypatch.setattr(CONFIG, "llm_model", "")
    assert CONFIG.active_model == "auto"
    monkeypatch.setattr(CONFIG, "llm_model", "auto:smart")
    assert CONFIG.active_model == "auto:smart"
    monkeypatch.setattr(CONFIG, "llm_base_url", "")
    monkeypatch.setattr(CONFIG, "llm_model", "")
    assert CONFIG.active_model == CONFIG.model  # Ollama default unchanged


def test_openai_stream_against_gateway_stub(jarvis_env, monkeypatch):
    server, base_url = _start_stub()
    try:
        monkeypatch.setattr(CONFIG, "llm_base_url", base_url)
        monkeypatch.setattr(CONFIG, "llm_model", "")
        monkeypatch.setattr(CONFIG, "llm_api_key", "freellmapi-test-key")
        tools = [{
            "type": "function",
            "function": {
                "name": "get_projects",
                "description": "List projects",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": []},
            },
        }]
        events = list(llm.chat_stream([{"role": "user", "content": "hi"}], tools))
        deltas = "".join(event.get("text", "") for event in events if event["type"] == "delta")
        calls = [event["calls"] for event in events if event["type"] == "tool_calls"]
        assert deltas == "Hello"
        assert calls and calls[-1][0]["name"] == "get_projects"
        assert calls[-1][0]["id"] == "call_9"
        assert calls[-1][0]["arguments"] == {"query": "web"}
        # The request really went to the gateway as model "auto" with tools.
        assert captured["path"] == "/v1/chat/completions"
        assert captured["body"]["model"] == "auto"
        assert captured["body"]["tools"][0]["function"]["name"] == "get_projects"
    finally:
        server.shutdown()


def test_health_reports_gateway_models(jarvis_env, monkeypatch):
    from fastapi.testclient import TestClient

    server, base_url = _start_stub()
    try:
        monkeypatch.setattr(CONFIG, "llm_base_url", base_url)
        monkeypatch.setattr(CONFIG, "llm_model", "auto")
        monkeypatch.setattr(CONFIG, "llm_api_key", "freellmapi-test-key")
        with TestClient(app) as client:
            health = client.get("/api/health").json()
        check = health["checks"]["model_endpoint"]
        assert check["ok"] is True
        assert "3 model" in check["detail"]
    finally:
        server.shutdown()


def test_orchestrator_tool_result_carries_tool_call_id(jarvis_env, monkeypatch):
    seen_messages: list[list[dict]] = []
    calls = 0

    def fake_chat(messages, _tools):
        nonlocal calls
        calls += 1
        seen_messages.append([dict(message) for message in messages])
        if calls == 1:
            yield {"type": "tool_calls", "calls": [
                {"id": "call_42", "name": "get_projects", "arguments": {}}
            ]}
        else:
            yield {"type": "delta", "text": "Three projects, Sir."}

    monkeypatch.setattr(orchestrator, "chat_stream", fake_chat)
    monkeypatch.setattr(
        orchestrator,
        "execute_tool",
        lambda _name, _args: {"ok": True, "data": {"projects": []}, "error": None, "warnings": []},
    )
    events = list(orchestrator.run_turn("list my projects", "tool-id-test", specialist="general"))
    assert any(event.get("text") == "Three projects, Sir." for event in events)
    second_round = seen_messages[1]
    tool_messages = [m for m in second_round if m.get("role") == "tool"]
    assert tool_messages and tool_messages[0].get("tool_call_id") == "call_42"
    assistant_calls = [m for m in second_round if m.get("role") == "assistant" and m.get("tool_calls")]
    assert assistant_calls[0]["tool_calls"][0]["id"] == "call_42"


def _load_setup_module():
    path = Path(__file__).resolve().parent.parent / "scripts" / "setup_freellmapi.py"
    spec = importlib.util.spec_from_file_location("setup_freellmapi", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_script_env_handling(tmp_path, monkeypatch):
    module = _load_setup_module()

    # FreeLLMAPI .env: generates a key once, then never overwrites it.
    module.ensure_env_file(tmp_path, 3001)
    first = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "^" not in first and "ENCRYPTION_KEY=" in first and "PORT=3001" in first
    module.ensure_env_file(tmp_path, 3001)
    assert (tmp_path / ".env").read_text(encoding="utf-8") == first

    # JARVIS .env: fills blanks, preserves Sir's own values, never adds a key.
    jarvis_env = tmp_path / "jarvis.env"
    jarvis_env.write_text("JARVIS_LLM_BASE_URL=\nJARVIS_LLM_MODEL=\nJARVIS_LLM_API_KEY=\n", encoding="utf-8")
    monkeypatch.setattr(module, "JARVIS_ENV", jarvis_env)
    module.write_jarvis_env(3001)
    text = jarvis_env.read_text(encoding="utf-8")
    assert "JARVIS_LLM_BASE_URL=http://127.0.0.1:3001/v1" in text
    assert "JARVIS_LLM_MODEL=auto" in text
    assert "JARVIS_LLM_API_KEY=\n" in text  # left for Sir to paste; nothing invented

    jarvis_env.write_text("JARVIS_LLM_BASE_URL=http://example.test/v1\n", encoding="utf-8")
    module.write_jarvis_env(3001)
    text = jarvis_env.read_text(encoding="utf-8")
    assert "http://example.test/v1" in text  # existing value preserved
    assert "JARVIS_LLM_MODEL=auto" in text
