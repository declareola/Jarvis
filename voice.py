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


def wakeword_status() -> dict[str, Any]:
    """openWakeWord server wake word: library + model files present?"""
    library = importlib.util.find_spec("openwakeword") is not None
    models_present = False
    if library:
        try:
            import openwakeword

            models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
            needed = [
                f"{CONFIG.wakeword_model}.onnx",
                "embedding_model.onnx",
                "melspectrogram.onnx",
            ]
            models_present = all((models_dir / name).is_file() for name in needed)
        except Exception:  # noqa: BLE001 - status reporting must never fail
            models_present = False
    return {"library": library, "models_present": models_present, "model": CONFIG.wakeword_model, "available": bool(library and models_present)}


def download_wake_models() -> dict[str, Any]:
    """Download openWakeWord model files on this machine (one-time setup for
    server-side wake-word detection). Fails plainly without the library."""
    status = wakeword_status()
    if not status["library"]:
        raise VoiceError(
            "openWakeWord is not installed. Install requirements-local.txt first, "
            "or use the browser wake word (Chrome/Edge) in the JARVIS UI.")
    if status["available"]:
        return {**status, "downloaded": False,
                "note": "Wake-word models already present; nothing downloaded."}
    try:
        from openwakeword.utils import download_models

        download_models()
    except Exception as exc:  # noqa: BLE001 - plain failure, never a fake success
        raise VoiceError(f"Wake-word model download failed ({exc.__class__.__name__}). "
                         "Check the machine's internet connection and retry.") from exc
    after = wakeword_status()
    return {**after, "downloaded": True,
            "note": ("Models downloaded; server wake word ready."
                     if after["available"] else
                     "Download ran but models are still missing — check disk/network and retry.")}


_wake_model: Any = None


def detect_wake_word(wav_bytes: bytes) -> dict[str, Any]:
    """Score a 16 kHz mono WAV clip for the configured wake word (openWakeWord).

    Honest paths: library missing, model files missing (run download_models()
    on this machine), wrong sample rate, or unreadable WAV all fail plainly.
    A silent clip scores near zero and simply returns detected=false.
    """
    import io
    import wave

    status = wakeword_status()
    if not status["library"]:
        raise VoiceError(
            "Server wake word (openWakeWord) is not installed. Install requirements-local.txt, "
            "or use the browser wake word in Chrome/Edge."
        )
    if not status["models_present"]:
        raise VoiceError(
            "openWakeWord model files are missing. Run once on this machine: "
            'python -c "from openwakeword.utils import download_models; download_models()"'
        )
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as handle:
            if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                raise VoiceError("Wake word clips must be 16 kHz mono 16-bit WAV.")
            frames = handle.readframes(handle.getnframes())
    except VoiceError:
        raise
    except (wave.Error, EOFError, OSError) as exc:
        raise VoiceError("That audio is not a readable WAV file.") from exc

    global _wake_model
    try:
        import numpy as np
        from openwakeword.model import Model

        if _wake_model is None:
            _wake_model = Model(
                wakeword_models=[CONFIG.wakeword_model],
                inference_framework="onnx",
                enable_speex=False,
            )
        audio = np.frombuffer(frames, dtype=np.int16)
        best = 0.0
        for start in range(0, max(len(audio), 1), 1280):
            chunk = audio[start:start + 1280]
            if len(chunk) < 1280:
                chunk = np.pad(chunk, (0, 1280 - len(chunk)))
            scores = _wake_model.predict(chunk)
            value = float(scores.get(CONFIG.wakeword_model, 0.0) or 0.0)
            best = max(best, value)
    except VoiceError:
        raise
    except Exception as exc:  # noqa: BLE001 - plain failure, never a guessed detection
        raise VoiceError(f"Wake word detection failed ({exc.__class__.__name__}).") from exc
    return {"detected": best >= 0.5, "score": round(best, 4), "model": CONFIG.wakeword_model}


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
