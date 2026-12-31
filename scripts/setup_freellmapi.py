"""Install FreeLLMAPI (https://github.com/tashfeenahmed/freellmapi) and point
JARVIS at it, so JARVIS runs on free-tier models through one local,
OpenAI-compatible endpoint (http://127.0.0.1:3001/v1, model "auto").

What this does:
  1. Clones (or updates) tashfeenahmed/freellmapi into --dir (default:
     ~/freellmapi, the same place upstream's installer uses).
  2. npm-installs and builds it (server + dashboard client).
  3. Writes FreeLLMAPI's own .env with a generated ENCRYPTION_KEY (only if
     one is not already there; the key is never printed).
  4. With --write-env, sets JARVIS_LLM_BASE_URL and JARVIS_LLM_MODEL=auto in
     JARVIS's .env. It never writes or prints any API key: after starting
     FreeLLMAPI you add your free provider keys (Groq, Google, OpenRouter,
     ...) on its Keys page, copy the unified key shown there, and paste it
     into JARVIS_LLM_API_KEY yourself.

Usage:
    python scripts/setup_freellmapi.py [--dir PATH] [--port 3001]
                                       [--update] [--write-env] [--start]

Requires git and Node.js >= 20.18 (npm). Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/tashfeenahmed/freellmapi.git"
ROOT = Path(__file__).resolve().parent.parent
JARVIS_ENV = ROOT / ".env"


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    shown = " ".join(cmd)
    print(f"$ {shown}", flush=True)
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=check)


def node_version_ok() -> bool:
    node = shutil.which("node")
    if not node:
        print("Node.js was not found. Install Node.js 20.18 or later from https://nodejs.org/ and re-run.")
        return False
    out = subprocess.run([node, "--version"], capture_output=True, text=True, check=False)
    match = re.search(r"v(\d+)\.(\d+)", out.stdout or "")
    if not match or (int(match.group(1)), int(match.group(2))) < (20, 18):
        print(f"Node.js {out.stdout.strip()} is too old; FreeLLMAPI needs >= 20.18.0.")
        return False
    if not shutil.which("npm") or not shutil.which("git"):
        print("npm and git must both be on PATH.")
        return False
    return True


def ensure_env_file(freellm_dir: Path, port: int) -> None:
    env_path = freellm_dir / ".env"
    existing = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    if "ENCRYPTION_KEY=" in existing and re.search(r"^ENCRYPTION_KEY=\S+", existing, re.M):
        print("FreeLLMAPI .env already has an encryption key; leaving it untouched.")
        return
    lines = {line.split("=", 1)[0]: line for line in existing.splitlines() if "=" in line}
    lines["ENCRYPTION_KEY"] = f"ENCRYPTION_KEY={secrets.token_hex(32)}"
    lines["PORT"] = f"PORT={port}"
    env_path.write_text("\n".join(lines.values()) + "\n", encoding="utf-8")
    print(f"Wrote {env_path} with a generated encryption key (not printed).")


def write_jarvis_env(port: int) -> None:
    wanted = {
        "JARVIS_LLM_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "JARVIS_LLM_MODEL": "auto",
    }
    existing = JARVIS_ENV.read_text(encoding="utf-8") if JARVIS_ENV.exists() else ""
    out_lines: list[str] = []
    seen: set[str] = set()
    for line in existing.splitlines():
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in wanted:
            seen.add(key)
            value = line.split("=", 1)[1].strip()
            # Fill blanks; never overwrite a value Sir already set.
            out_lines.append(line if value else f"{key}={wanted[key]}")
        else:
            out_lines.append(line)
    for key, value in wanted.items():
        if key not in seen:
            out_lines.append(f"{key}={value}")
    JARVIS_ENV.write_text("\n".join(out_lines).rstrip() + "\n", encoding="utf-8")
    print(f"Updated {JARVIS_ENV}: JARVIS_LLM_BASE_URL and JARVIS_LLM_MODEL.")
    print("Now paste the unified key from FreeLLMAPI's Keys page into JARVIS_LLM_API_KEY in that file.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default=str(Path.home() / "freellmapi"), help="Where to install FreeLLMAPI (default ~/freellmapi)")
    parser.add_argument("--port", type=int, default=3001, help="FreeLLMAPI port (default 3001)")
    parser.add_argument("--update", action="store_true", help="git pull --ff-only if the clone already exists")
    parser.add_argument("--write-env", action="store_true", help="Point JARVIS .env at the local FreeLLMAPI endpoint")
    parser.add_argument("--start", action="store_true", help="Start FreeLLMAPI when the build finishes (Ctrl+C stops it)")
    args = parser.parse_args()

    if not node_version_ok():
        return 1

    target = Path(args.dir).expanduser()
    if (target / ".git").exists():
        print(f"Existing clone found at {target}")
        if args.update:
            run(["git", "pull", "--ff-only"], cwd=target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--depth", "1", REPO_URL, str(target)])

    run(["npm", "install"], cwd=target)
    # Dashboard client included so http://127.0.0.1:<port> works for adding keys.
    build = subprocess.run(["npm", "run", "build"], cwd=str(target), check=False)
    if build.returncode != 0:
        print("Full build failed; building the server only (API works, dashboard may not).")
        run(["npm", "run", "build:server"], cwd=target)

    ensure_env_file(target, args.port)
    if args.write_env:
        write_jarvis_env(args.port)

    start_cmd = "node server/dist/index.js"
    print("\nFreeLLMAPI installed.")
    print(f"Start it with:  cd {target} && {start_cmd}")
    print(f"Then open http://127.0.0.1:{args.port} , create the dashboard account,")
    print("add free provider keys on the Keys page (Groq/Google/OpenRouter/etc.),")
    print("and copy the unified key into JARVIS_LLM_API_KEY in JARVIS's .env.")
    print("JARVIS then uses JARVIS_LLM_BASE_URL=http://127.0.0.1:3001/v1 with model \"auto\".")
    print("Note: with a remote free-tier model, your prompts go to that provider;")
    print("keep Ollama (no JARVIS_LLM_BASE_URL) for fully private local chat.")

    if args.start:
        env = {**os.environ, "PORT": str(args.port)}
        print("\nStarting FreeLLMAPI (Ctrl+C to stop)…")
        return subprocess.run(["node", "server/dist/index.js"], cwd=str(target), env=env, check=False).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
