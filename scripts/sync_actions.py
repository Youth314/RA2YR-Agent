#!/usr/bin/env python3
"""Replace the application home's Action defaults with the packaged copy."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.actions.loader import sync_defaults  # noqa: E402
from ra2yr_agent.paths import AgentHome  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Atomically replace <home>/learning/actions/default; user Actions are kept.")
    parser.add_argument("--home", help="application home (defaults to RA2YR_AGENT_HOME)")
    args = parser.parse_args(argv)
    home = AgentHome(Path(args.home)) if args.home else AgentHome.from_env()
    target = sync_defaults(home)
    print(f"synced {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
