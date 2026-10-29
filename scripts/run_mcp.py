#!/usr/bin/env python3
"""Run the MCP server against one prepared game instance."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.mcp.server import main  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=None,
                        help="Game runtime config of the instance to serve")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    main(args.config)
