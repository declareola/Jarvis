"""Run JARVIS locally. The safe default is loopback-only."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

# Match the application's configuration source before making bind decisions.
load_dotenv(Path(__file__).resolve().with_name(".env"))


def main() -> None:
    mode = os.environ.get("JARVIS_MODE", "local").lower()
    if mode == "local":
        # Local mode is a safety boundary, not just a default. Never allow an
        # environment variable to expose the personal assistant publicly.
        host = "127.0.0.1"
    elif mode == "cloud":
        # Serverless deployments use api/index.py. If run.py is used for a
        # reverse-proxied cloud process, never default to a public bind.
        host = os.environ.get("JARVIS_HOST", "127.0.0.1")
    else:
        raise ValueError("JARVIS_MODE must be 'local' or 'cloud'.")
    port = int(os.environ.get("JARVIS_PORT", "8000"))
    uvicorn.run("main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
