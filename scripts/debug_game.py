#!/usr/bin/env python3
"""Run the bounded EnginePort debugging CLI without starting a game."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.debug_cli import main


if __name__ == "__main__":
    raise SystemExit(main())
