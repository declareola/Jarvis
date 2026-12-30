"""Voice adapters (V2/M4): optional server speech-to-text and text-to-speech.

The browser path (Web Speech API) needs no server configuration and is the
default in the UI. These adapters are for browsers without speech support
and for a fully local setup:

- Speech-to-text: faster-whisper if installed (requirements-voice.txt).
- Text-to-speech: a local Piper binary + voice model if configured
  (JARVIS_PIPER_BINARY, JARVIS_PIPER_VOICE).

When neither is available the functions say so plainly. Nothing is faked:
there is no canned audio and no invented transcript.
"""

from __future__ import annotations

import importlib.util
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from config import CONFIG

MAX_AUDIO_BYTES = 25 * 1024 * 1024
_ALLOWED_SUFFIXES = {".webm", ".wav", ".mp3", ".ogg", ".opus", ".m4a", ".flac"}

_whisper_model: Any = None


class VoiceError(Exception):
    pass


def stt_available() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def tts_available() -> bool:
    return bool(
        CONFIG.piper_binary
        and CONFIG.piper_voice
        and Path(CONFIG.piper_voice).is_file()
    )


def _get_whisper_model() -> Any:
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        _whisper_model = WhisperModel(CONFIG.whisper_model, device="cpu", compute_type="int8")
    return _whisper_model


def transcribe_audio(data: bytes, filename: str = "", language: str | None = None) -> str:
    if not data:
        raise VoiceError("No audio was received.")
    if len(data) > MAX_AUDIO_BYTES:
        raise VoiceError("Recording is too large (25 MB limit).")
    if not stt_available():
        raise VoiceError(
            "Server speech-to-text is not installed. Use voice input in Chrome or Edge, "
            "or install requirements-voice.txt (faster-whisper) on the JARVIS machine."
        )
    suffix = Path(filename or "").suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES:
        suffix = ".webm"
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(data)
            temp_path = handle.name
        model = _get_whisper_model()
        segments, _info = model.transcribe(
            temp_path, language=(language or CONFIG.voice_language or None), vad_filter=True
        )
        text = "".join(segment.text for segment in segments).strip()
    except VoiceError:
        raise
    except Exception as exc:  # noqa: BLE001 - plain failure, never an invented transcript
        raise VoiceError(
            f"Speech-to-text failed ({exc.__class__.__name__}). "
            "Use Chrome/Edge voice input or type the message instead."
        ) from exc
    finally:
        try:
            Path(temp_path).unlink(missing_ok=True)
        except (OSError, NameError):
            pass
    if not text:
        raise VoiceError("No speech could be heard in that recording.")
    return text


def synthesize_speech(text: str) -> bytes:
    cleaned = (text or "").strip()
    if not cleaned:
        raise VoiceError("There is no text to read aloud.")
    if len(cleaned) > 4000:
        cleaned = cleaned[:4000]
    if not tts_available():
        raise VoiceError(
            "Server text-to-speech (Piper) is not configured. The browser read-aloud button "
            "works in Chrome/Edge; for local Piper output set JARVIS_PIPER_BINARY and JARVIS_PIPER_VOICE."
        )
    assert CONFIG.piper_voice is not None
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        out_path = handle.name
    try:
        result = subprocess.run(
            [CONFIG.piper_binary, "--model", str(CONFIG.piper_voice), "--output_file", out_path],
            input=cleaned,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0 or not Path(out_path).is_file() or Path(out_path).stat().st_size == 0:
            raise VoiceError(f"Piper speech failed (exit {result.returncode}). No audio was produced.")
        return Path(out_path).read_bytes()
    except VoiceError:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        raise VoiceError(f"Piper speech failed ({exc.__class__.__name__}). No audio was produced.") from exc
    finally:
        try:
            Path(out_path).unlink(missing_ok=True)
        except OSError:
            pass
