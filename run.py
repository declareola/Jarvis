"""Run JARVIS locally. The safe default is loopback-only."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    mode = os.environ.get("JARVIS_MODE", "local").lower()
    if mode == "local":
        # Local mode is a safety boundary, not just a default. Never allow an
        # environment variable to expose the personal assistant publicly.
        host = "127.0.0.1"
    else:
        host = os.environ.get("JARVIS_HOST", "0.0.0.0")
    port = int(os.environ.get("JARVIS_PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
