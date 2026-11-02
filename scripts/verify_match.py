#!/usr/bin/env python3
"""Check that every seat directory of one match describes the same game."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.runtime.instance import default_config_path, match_instances  # noqa: E402
from ra2yr_agent.runtime.match_check import check_match  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=None,
                        help="运行配置；默认为 RA2YR_GAME_CONFIG 或仓库配置")
    args = parser.parse_args()
    path = args.config if args.config is not None else default_config_path()
    try:
        config = json.loads(Path(path).read_text())
        directories = [item["target_dir"] for item in match_instances(config)]
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"verify_match failed: {error}", file=sys.stderr)
        return 1
    problems = check_match(directories)
    for problem in problems:
        print(f"ERROR: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"PASS: {len(directories)} seat(s) of {path} describe the same match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
