"""One-time linkedin authorisation for JARVIS (see docs/SOCIAL.md).

    python scripts/connect_linkedin.py            # browser sign-in (loopback)
    python scripts/connect_linkedin.py --dry-run  # print auth URL + setup steps only
    python scripts/connect_linkedin.py --manual   # paste-the-code mode (headless)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from oauth_loopback import run_connect  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Connect linkedin to JARVIS")
    parser.add_argument("--dry-run", action="store_true", help="print auth URL + steps, contact nobody")
    parser.add_argument("--manual", action="store_true", help="paste-the-code mode (no loopback server)")
    return run_connect("linkedin", 8768, parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
