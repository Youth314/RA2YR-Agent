#!/usr/bin/env python3
"""Delete application log runs older than a threshold, only after confirmation.

Prints the plan by default and changes nothing; --confirm performs the deletion.
Never touches diagnostics bundles, game directories or non-log files.
"""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.evidence import prune, prune_plan
from ra2yr_agent.paths import AgentHome


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--older-than-days", type=float, required=True)
    parser.add_argument("--confirm", action="store_true",
                        help="Actually delete the listed runs; without it this is a dry run")
    args = parser.parse_args(argv)
    try:
        home = AgentHome.from_env()
        result = (prune(home, args.older_than_days) if args.confirm
                  else prune_plan(home, args.older_than_days))
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"error_code": type(exc).__name__, "message": str(exc)},
                         ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
