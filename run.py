"""Run JARVIS locally. The safe default is loopback-only."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    mode = os.environ.get("JARVIS_MODE", "local").lower()
    default_host = "127.0.0.1" if mode == "local" else "0.0.0.0"
    host = os.environ.get("JARVIS_HOST", default_host)
    port = int(os.environ.get("JARVIS_PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
