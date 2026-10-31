#!/usr/bin/env python3
"""Read-only SYNC dump comparison and multiplayer command timeline extraction."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.desync_diagnostics import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
