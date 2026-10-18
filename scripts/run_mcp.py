#!/usr/bin/env python3
"""Run the Phase 1 read-only MCP server from a repository checkout."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.mcp.server import main  # noqa: E402


if __name__ == "__main__":
    main()
