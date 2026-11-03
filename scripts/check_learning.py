#!/usr/bin/env python3
"""Validate trusted learning Actions and optionally run workspace-local offline tests."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
if __package__:
    from .new_action import home_for_root
else:
    from new_action import home_for_root
from ra2yr_agent.mcp.catalog import build_catalog  # noqa: E402
from ra2yr_agent.paths import HOME_ENV  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learning-root", type=Path, required=True)
    parser.add_argument("--tests", action="store_true", help="also execute tests/ in this learning repository")
    args = parser.parse_args(argv)
    try:
        home = home_for_root(args.learning_root)
        # This process is disposable; never let an inherited legacy config point
        # validation at another deployment or mutate the calling shell.
        os.environ[HOME_ENV] = str(home.root)
        os.environ["RA2YR_ACTIONS_CONFIG"] = str(home.file("config", "actions.local.json"))
        catalog = build_catalog()
        try:
            extensions = [tool["name"] for tool in catalog.tools
                          if tool.get("_meta", {}).get("ra2yr_extension") is True]
            print(f"Learning Actions validated; enabled tools: {', '.join(extensions) or '(none)'}")
        finally:
            catalog.close()
        if args.tests:
            tests = args.learning_root / "tests"
            if tests.is_symlink() or not tests.is_dir():
                raise ValueError("learning tests/ must be a regular directory")
            env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(args.learning_root), str(ROOT / "src")))}
            return subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(tests), "-v"],
                                  cwd=args.learning_root, env=env, check=False).returncode
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
        print(f"Learning validation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
