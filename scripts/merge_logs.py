#!/usr/bin/env python3
"""Merge per-process JSONL evidence into one wall-clock ordered timeline.

Reads only application logs under RA2YR_AGENT_HOME; performs no game or network
access and never rewrites the source files.
"""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent import log_merge
from ra2yr_agent.paths import AgentHome


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", help="keep one component: python, host or engine")
    parser.add_argument("--trace", dest="trace_id", help="keep one trace id")
    parser.add_argument("--summary", action="store_true",
                        help="print counts and time span instead of every record")
    args = parser.parse_args(argv)
    try:
        home = AgentHome.from_env()
        merged = log_merge.merge(home.directory("logs"),
                                 component=args.component, trace_id=args.trace_id)
        if args.summary:
            merged.pop("records")
            print(json.dumps(merged, ensure_ascii=True, allow_nan=False))
            return 0
        for record in merged.pop("records"):
            print(json.dumps({"source_meta": merged | {"records": None},
                              "event": record}, ensure_ascii=True,
                             allow_nan=False, separators=(",", ":")))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"error_code": type(exc).__name__, "message": str(exc)},
                         ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
