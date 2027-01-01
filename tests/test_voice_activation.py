"""Voice activation ("Hey JARVIS"): wake word → greeting → command →
execution → resume listening, on the dashboard and in chat; server
openWakeWord tooling with honest plain failures."""

from __future__ import annotations

from pathlib import Path

import pytest
import voice as voice_module
from tools import execute_tool

ROOT = Path(__file__).resolve().parent.parent


def _read(path: str) -> str:
    return (ROOT / "frontend" / path).read_text(encoding="utf-8")


def test_dashboard_has_voice_controls(jarvis_env):
    html = _read("index.html")
    for marker in ("omega-mic-btn", "omega-wake-btn", "omega-voice-status"):
        assert marker in html, marker


def test_activation_sequence_logic_present(jarvis_env):
    js = _read("app.js")
    for marker in ("activateJarvis", "At your service, Sir.", "resumeWakeLoop",
                   "pauseWakeLoop", "listenForCommand", "jarvis_wake",
                   "command-listening", "Hey JARVIS"):
        assert marker in js, marker
    # push-to-talk and wake share the single submit path into chat
    assert "submitVoiceText" in js
    # greeting spoken via synthesis when activated
    assert "speakGreeting" in js


def test_activation_visual_states_styled(jarvis_env):
    css = _read("styles.css")
    for marker in (".wake-listening", ".jarvis-activated", ".command-listening",
                   "@keyframes activatedPulse"):
        assert marker in css, marker


def test_voice_status_tool_reports_honestly(jarvis_env):
    result = execute_tool("voice_status", {})
    assert result.get("ok") is True
    data = result["data"]
    assert set(data) >= {"wakeword", "server_transcription", "server_speech"}
    assert "available" in data["wakeword"]


def test_download_wake_models_gated_and_plain_failure(jarvis_env):
    prepared = execute_tool("download_wake_models", {})
    # approval-gated: must not run (or download anything) unapproved
    assert prepared.get("ok") is False
    assert prepared.get("approval_required") is True or "approval" in str(prepared).lower()
    status = voice_module.wakeword_status()
    if not status["library"]:
        with pytest.raises(voice_module.VoiceError, match="not installed"):
            voice_module.download_wake_models()
    elif status["available"]:
        out = voice_module.download_wake_models()
        assert out["downloaded"] is False  # already present: no network touched
    # library present but models missing: downloading needs the network, so
    # the suite deliberately does not call it (covered by the gated-tool assert).


# ---- Multi-turn voice conversation (Mk II) ----

def test_conversation_state_and_classifier_present(jarvis_env):
    js = _read("app.js")
    assert "const conversation" in js
    assert "function classifyUtterance" in js
    for intent in ("'greeting'", "'ack'", "'followup'", "'command'", "'end'"):
        assert intent in js, intent


def test_followup_listening_loop_present(jarvis_env):
    js = _read("app.js")
    assert "function listenForFollowup" in js
    assert "function settleFollowup" in js
    assert "function scheduleFollowupListen" in js
    assert "function handleVoiceTurn" in js
    # Silence ends the conversation and returns to wake-word watch.
    assert "endConversation('')" in js
    assert "Standing by" in js


def test_voice_entry_points_route_through_conversation(jarvis_env):
    js = _read("app.js")
    # Post-wake capture, same-breath activation and follow-up settling all
    # route through the conversation handler.
    assert js.count("handleVoiceTurn(") >= 4  # def + finishCommand + activateJarvis + settleFollowup


def test_done_event_speaks_and_reopens_mic_in_conversation(jarvis_env):
    js = _read("app.js")
    assert "noteAssistantReply(spokenReply)" in js
    assert "scheduleFollowupListen()" in js
    # Wake loop must not fight an awaiting follow-up.
    assert "conversation.awaitingFollowup" in js


def test_elliptical_followup_carries_antecedent(jarvis_env):
    js = _read("app.js")
    assert "following up on my last voice message" in js
