#!/usr/bin/env python3
"""Inspect stored game evidence or explicitly collect it; never start a game."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.evidence import collect, diagnose, read_limited
from ra2yr_agent.paths import AgentHome
from ra2yr_agent.runtime.instance import match_instances, default_config_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--target", type=Path, action="append", default=[])
    parser.add_argument("--probe", action="store_true", help="Explicitly perform one read-only game query per seat")
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--collect", action="store_true", help="Create a new HOME/diagnostics evidence bundle")
    parser.add_argument("--include-raw", action="store_true", help="Include raw game logs/reports; inspect private content before sharing")
    args = parser.parse_args(argv)
    try:
        if not 0 < args.timeout <= 10:
            raise ValueError("timeout must be positive and at most 10 seconds")
        if args.include_raw and not args.collect:
            raise ValueError("--include-raw requires --collect")
        targets, seats = list(args.target), []
        config = args.config or default_config_path()
        if args.config is not None or (not targets and config.is_file()):
            content = json.loads(read_limited(config))
            if not isinstance(content, dict):
                raise ValueError("configuration must be an object")
            seats = match_instances(content)
            targets.extend(Path(seat["target_dir"]) for seat in seats)
        if len(targets) > 8:
            raise ValueError("at most eight game targets are supported")
        if any(not target.is_absolute() for target in targets):
            raise ValueError("game targets must be absolute paths")
        if args.probe and not seats:
            raise ValueError("--probe requires a configuration with service ports")
        home = AgentHome.from_env(required=args.collect)
        result = collect(home, targets, include_raw=args.include_raw) if args.collect else diagnose(home, targets)
        if args.probe:
            from ra2yr_agent.engine_port import EnginePort
            probes = []
            for seat in seats:
                engine = None
                try:
                    engine = EnginePort(host="127.0.0.1", port=seat["port"], timeout=args.timeout)
                    info = engine.get_game_info()
                    probes.append({"seat": seat["seat"], "query_succeeded": True, "frame": info.get("frame")})
                except Exception as exc:
                    probes.append({"seat": seat["seat"], "query_succeeded": False,
                                   "error_code": type(exc).__name__, "state": "unknown"})
                finally:
                    if engine is not None:
                        engine.close()
            result["probes"] = probes
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0 if result.get("complete", True) else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error_code": type(exc).__name__, "message": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
