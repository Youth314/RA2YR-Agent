#!/usr/bin/env python3
"""Compare one target building across two seats at matching frame numbers.

Read-only: samples both seats, keeps every observation, and compares values only
at frames both seats actually reported. It never sends commands or creates state.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.engine_port import EnginePort
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppClient
from ra2yr_agent.engine.ra2yrcpp.observations import RA2YRCppObservationReader
from ra2yr_agent.runtime.instance import match_instances

FIELDS = ["id", "type_name", "health", "position", "being_repaired"]


CELL_SIZE = 256


def world_of(cell: tuple[int, int]) -> tuple[int, int]:
    return (cell[0] * CELL_SIZE + CELL_SIZE // 2, cell[1] * CELL_SIZE + CELL_SIZE // 2)


def summarize_raw(state, cell: tuple[int, int]) -> dict:
    """Read both seats' own simulation, not the fog-filtered local view."""
    wanted = world_of(cell)
    found = [obj for obj in state.objects
             if obj.object_type == 6 and obj.HasField("coordinates")
             and (obj.coordinates.x, obj.coordinates.y) == wanted]
    if len(found) != 1:
        raise ValueError(f"raw state matched {len(found)} buildings at {cell}")
    obj = found[0]
    house = next((row for row in state.houses if row.self == obj.pointer_house), None)
    return {"frame": state.current_frame, "health": obj.health, "maximum": None,
            "being_repaired": obj.being_repaired,
            "credits": house.money if house is not None else None,
            "type_name": None}


def raw_sample(port: int, cell: tuple[int, int], timeout: float) -> dict:
    client = RA2YRCppClient(port=port, timeout=timeout)
    state = RA2YRCppObservationReader(client=client).read_value("game_state").data.game_state
    return summarize_raw(state, cell)


def sample(port: EnginePort, *, cell: tuple[int, int] | None, type_name: str | None) -> dict:
    rows = port.query_buildings(visible=True, fields=FIELDS)["buildings"]
    if cell is not None:
        rows = [row for row in rows
                if (row["position"]["cell_x"], row["position"]["cell_y"]) == cell]
    if type_name is not None:
        rows = [row for row in rows if row["type_name"] == type_name]
    if len(rows) != 1:
        raise ValueError(f"target matched {len(rows)} buildings; exactly one is required")
    row = rows[0]
    info = port.get_game_info()
    player = port.get_player_state().get("player") or {}
    return {"frame": info["frame"], "health": row["health"]["current"],
            "maximum": row["health"]["maximum"], "being_repaired": row["being_repaired"],
            "credits": player.get("money"), "type_name": row["type_name"]}


def compare(samples: dict[str, list[dict]]) -> dict:
    """Compare only frames both seats observed, so no cross-frame inference is made."""
    left = {row["frame"]: row for row in samples["a"]}
    right = {row["frame"]: row for row in samples["b"]}
    shared = sorted(set(left) & set(right))
    lines = []
    for frame in shared:
        first, second = left[frame], right[frame]
        lines.append({
            "frame": frame,
            "a": {k: first[k] for k in ("health", "being_repaired", "credits")},
            "b": {k: second[k] for k in ("health", "being_repaired", "credits")},
            "match": (first["health"], first["being_repaired"], first["credits"])
                     == (second["health"], second["being_repaired"], second["credits"]),
        })
    mismatches = [line for line in lines if not line["match"]]
    return {"shared_frames": len(shared), "frames": lines[:200],
            "mismatches": len(mismatches),
            "first_mismatch": mismatches[0] if mismatches else None,
            "skew": (max(right) - min(left)) if left and right else None}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--seat-a", type=int, default=0)
    parser.add_argument("--seat-b", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--interval", type=float, default=0.0,
                        help="pause between rounds; 0 samples as fast as both seats answer")
    parser.add_argument("--cell", help="target cell as x,y")
    parser.add_argument("--type-name", help="target building type name")
    parser.add_argument("--raw", action="store_true",
                        help="compare each seat's own simulation instead of its visible view")
    args = parser.parse_args(argv)
    try:
        if not 0 <= args.interval <= 10 or not 0.1 <= args.duration <= 600:
            raise ValueError("interval must be 0-10 s and duration 0.1-600 s")
        cell = None
        if args.cell:
            parts = args.cell.split(",")
            if len(parts) != 2:
                raise ValueError("--cell must be x,y")
            cell = (int(parts[0]), int(parts[1]))
        if cell is None and not args.type_name:
            raise ValueError("name --cell or --type-name so one target is unambiguous")
        seats = {row["seat"]: row for row in match_instances(
            json.loads(args.config.read_text(encoding="utf-8")))}
        endpoints = {}
        for label, index in (("a", args.seat_a), ("b", args.seat_b)):
            if index not in seats:
                raise ValueError(f"config has no seat {index}")
            endpoints[label] = seats[index]["port"]
        samples: dict[str, list[dict]] = {"a": [], "b": []}
        ports = {label: EnginePort(port=port, timeout=args.timeout)
                 for label, port in endpoints.items()}
        try:
            deadline = time.monotonic() + args.duration
            # Both seats are read concurrently so their frame counters drift as
            # little as possible; frames still only match exactly, never by guess.
            with ThreadPoolExecutor(max_workers=2) as pool:
                while time.monotonic() < deadline:
                    if args.raw:
                        if cell is None:
                            raise ValueError("--raw needs --cell")
                        futures = {label: pool.submit(raw_sample, port, cell, args.timeout)
                                   for label, port in endpoints.items()}
                    else:
                        futures = {label: pool.submit(sample, port, cell=cell,
                                                      type_name=args.type_name)
                                   for label, port in ports.items()}
                    for label, future in futures.items():
                        try:
                            samples[label].append(future.result())
                        except (ValueError, OSError, RuntimeError) as exc:
                            samples[label].append({"frame": None,
                                                   "error": type(exc).__name__})
                    if args.interval:
                        time.sleep(args.interval)
        finally:
            for port in ports.values():
                port.close()
        for label in ("a", "b"):
            samples[label] = [row for row in samples[label] if row.get("frame") is not None]
        result = compare(samples)
        result["samples"] = {label: len(rows) for label, rows in samples.items()}
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        if result["shared_frames"] == 0:
            return 2
        return 0 if result["mismatches"] == 0 else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error_code": type(exc).__name__, "message": str(exc)},
                         ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
