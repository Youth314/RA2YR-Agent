#!/usr/bin/env python3
"""Start, inspect and stop the game instance prepared in the configured directory."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.runtime import GameProcessError, GameProcessManager  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/game-runtime.local.json")
    parser.add_argument("--target", type=Path,
                        help="operate on this prepared directory instead of the configured one")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("start", help="launch the prepared game")
    actions.add_parser("status", help="report the game processes and the service port")
    actions.add_parser("focus", help="bring the game window to the front")
    actions.add_parser("stop", help="kill the processes started from the configured directory")
    args = parser.parse_args()

    manager = (GameProcessManager(target=args.target) if args.target is not None
               else GameProcessManager(args.config))
    try:
        if args.action == "start":
            _print_start(manager.start())
        elif args.action == "status":
            _print_status(manager.status())
        else:
            report = manager.status()
            game = report["game"]
            if game is None:
                if args.action == "stop":
                    print("No game process is running")
                    return 0
                raise GameProcessError("No game process is running")
            if args.action == "focus":
                manager.focus(game["game_id"])
                print(f"Focused: {game['game_id']} (pid {game['pid']})")
            else:
                _print_stop(manager.stop(game["game_id"], force=True))
    except (GameProcessError, OSError, ValueError) as error:
        print(f"{args.action} failed: {error}", file=sys.stderr)
        return 1
    return 0


def _print_start(report):
    game = report["game"]
    print(f"Started: {game['directory']}")
    print(f"Service {'listening' if game['engine_ready'] else 'not ready'}")
    affinity = report.get("affinity") or {}
    if not affinity.get("enabled", False):
        print("Affinity: disabled")
    elif affinity.get("cpu") is None:
        print(f"Affinity: not applied ({affinity.get('error', 'no seat')})")
    elif affinity.get("verified"):
        print(f"Affinity: cpu {affinity['cpu']} (mask {affinity['mask']})")
    else:
        reason = affinity.get("error") or f"mask reads back as {affinity.get('readback')}"
        print(f"Affinity: not verified ({reason})")


def _print_status(report):
    print(f"Directory: {report['directory']}")
    game = report["game"]
    print("Processes: " + (str(game["pid"]) if game else "none"))
    listening = "listening" if game and game["engine_ready"] else "not listening"
    print(f"Port {report['port']}: {listening}")


def _print_stop(report):
    if report["stopped"]:
        print(f"Stopped: {report['game_id']}")
    else:
        print(f"Still running: {report['game_id']}")


if __name__ == "__main__":
    raise SystemExit(main())
