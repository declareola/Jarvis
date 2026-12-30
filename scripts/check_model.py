"""M0 model check: time the first word and a full reply (PRD non-functional
requirement: first words within 5 seconds on the target PC).

Usage (from the project root, virtualenv active):
    python scripts/check_model.py

Fails plainly when the model endpoint is unreachable; nothing is invented.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import CONFIG  # noqa: E402
from llm import LLMError, chat_stream  # noqa: E402


def main() -> int:
    print(f"Provider: {CONFIG.llm_provider}")
    print(f"Model:    {CONFIG.active_model}")
    print(f"Endpoint: {CONFIG.llm_base_url or CONFIG.ollama_url}")
    messages = [
        {"role": "system", "content": "Reply in one short sentence."},
        {"role": "user", "content": "Confirm you are JARVIS and state the current Lagos time zone."},
    ]
    started = time.perf_counter()
    first_token_at: float | None = None
    text = ""
    try:
        for event in chat_stream(messages, tools=[]):
            if event["type"] == "delta":
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                text += event.get("text", "")
    except LLMError as exc:
        print(f"\nFAILED: {exc}")
        print("Start Ollama and pull the model, or set JARVIS_LLM_BASE_URL / JARVIS_LLM_MODEL.")
        return 1
    total = time.perf_counter() - started
    if first_token_at is None:
        print("\nFAILED: the model returned no text.")
        return 1
    first_word_seconds = first_token_at - started
    verdict = "PASS" if first_word_seconds <= 5.0 else "SLOW (first words after 5s; try a smaller model or shorter context)"
    print(f"\nFirst words in: {first_word_seconds:.2f}s [{verdict}]")
    print(f"Full reply in:  {total:.2f}s")
    print(f"Reply: {text.strip()[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
