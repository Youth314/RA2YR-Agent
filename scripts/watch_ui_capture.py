#!/usr/bin/env python3
"""Print UiCapture JSON Lines as readable, live action records."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ACTIONS = {
    1: "Move", 2: "NoMove", 3: "Enter", 4: "Self_Deploy", 5: "Attack",
    6: "Harvest", 7: "Select", 8: "ToggleSelect", 9: "Capture", 10: "Eaten",
    11: "Repair", 12: "Sell", 13: "SellUnit", 14: "NoSell", 15: "NoRepair",
    16: "Sabotage", 17: "Tote", 20: "Nuke", 26: "GuardArea", 27: "Heal",
    28: "Damage", 29: "GRepair", 33: "TogglePower", 37: "IronCurtain",
    38: "LightningStorm", 39: "ChronoSphere", 40: "ChronoWarp", 41: "ParaDrop",
    42: "PlaceWaypoint", 44: "EnterWaypointMode", 45: "FollowWaypoint",
    46: "SelectWaypoint", 47: "LoopWaypointPath", 48: "DragWaypoint",
    49: "AttackWaypoint", 50: "EnterWaypoint", 51: "PatrolWaypoint",
    52: "AreaAttack", 53: "IvanBomb", 55: "Detonate", 56: "DetonateAll",
    57: "DisarmBomb", 58: "SelectNode", 59: "AttackSupport", 60: "PlaceBeacon",
    61: "SelectBeacon", 62: "AttackMoveNav", 63: "AttackMoveTar",
    64: "Demolish", 65: "AmerParaDrop", 66: "PsychicDominator", 67: "SpyPlane",
    68: "GeneticConverter", 69: "ForceShield", 70: "NoForceShield",
    71: "Airstrike", 72: "PsychicReveal",
}
MISSIONS = {
    1: "Attack", 2: "Move", 3: "QMove", 4: "Retreat", 5: "Guard", 6: "Sticky",
    7: "Enter", 8: "Capture", 9: "Eaten", 10: "Harvest", 11: "Area_Guard",
    12: "Return", 13: "Stop", 14: "Ambush", 15: "Hunt", 16: "Unload",
    17: "Sabotage", 18: "Construction", 19: "Selling", 20: "Repair",
    21: "Rescue", 22: "Missile", 23: "Harmless", 24: "Open", 25: "Patrol",
    26: "ParadropApproach", 27: "ParadropOverfly", 28: "Wait", 29: "AttackMove",
}
RTTI = {1: "unit", 2: "aircraft", 6: "building", 15: "infantry"}
EVENTS = {
    1: "POWERON", 2: "POWEROFF", 3: "ALLY", 4: "MEGAMISSION",
    5: "MEGAMISSION_F", 6: "IDLE", 7: "SCATTER", 8: "DESTRUCT", 9: "DEPLOY",
    10: "DETONATE", 11: "PLACE", 14: "PRODUCE", 15: "SUSPEND",
    16: "ABANDON", 17: "PRIMARY", 18: "SPECIAL_PLACE", 21: "REPAIR",
    22: "SELL", 23: "SELLCELL", 26: "MESSAGE", 45: "ALLCHEER",
    46: "ABANDON_ALL",
}


def name(table: dict[int, str], value: object) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{table.get(number, '?')}({number})"


def mods_text(record: dict) -> str:
    value = record.get("mods") or {}
    active = [key for key in ("ctrl", "alt", "shift") if value.get(key)]
    return "+".join(active) if active else "-"


def selection_text(record: dict) -> str:
    value = record.get("selection")
    if not value:
        return "-"
    return ",".join(str(item) for item in value)


def describe(record: dict) -> str:
    kind = record.get("kind")
    frame = record.get("frame", "?")
    mods = mods_text(record)
    selection = selection_text(record)
    if kind == "click":
        cell = record.get("cell") or {}
        target = record.get("target")
        if isinstance(target, dict):
            target_text = (f"id={target.get('unique_id')}"
                           if target.get("valid") else
                           f"ptr={target.get('ptr')} invalid={target.get('error')}")
        else:
            target_text = "ground"
        return (f"frame={frame} CLICK   cell=({cell.get('x')},{cell.get('y')}) "
                f"target={target_text} mods={mods} selection=[{selection}]")
    if kind == "action":
        return (f"frame={frame} ACTION  {name(ACTIONS, record.get('action'))} "
                f"obj={record.get('object')} aux={record.get('aux')} "
                f"mods={mods} selection=[{selection}]")
    if kind == "mission":
        x = record.get("cell_x", "?")
        y = record.get("cell_y", "?")
        nx = record.get("nearest_x", "?")
        ny = record.get("nearest_y", "?")
        rtti = record.get("target_rtti", 0)
        target_kind = record.get("source")
        if rtti:
            target_kind = f"{target_kind}:{RTTI.get(rtti, rtti)}"
        return (f"frame={frame} MISSION {name(MISSIONS, record.get('mission'))} "
                f"target={target_kind} target_id={record.get('target_id')} "
                f"cell=({x},{y}) nearest=({nx},{ny}) mods={mods} "
                f"selection=[{selection}] caller={record.get('caller')}")
    if kind == "event":
        return (f"frame={frame} EVENT   {name(EVENTS, record.get('event'))} "
                f"obj={record.get('object')} mods={mods} "
                f"selection=[{selection}] caller={record.get('caller')}")
    if kind == "mark":
        return f"frame={frame} MARK    {record.get('label', '')}"
    return json.dumps(record, ensure_ascii=False, sort_keys=True)


def follow(path: Path, from_start: bool) -> None:
    while not path.exists():
        print(f"waiting for {path} ...", flush=True)
        time.sleep(0.5)
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        if not from_start:
            stream.seek(0, os.SEEK_END)
        while True:
            line = stream.readline()
            if not line:
                time.sleep(0.2)
                continue
            line = line.strip()
            if not line:
                continue
            stamp = time.strftime("%H:%M:%S")
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(f"[{stamp}] {line}", flush=True)
                continue
            print(f"[{stamp}] {describe(record)}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=Path("ui-capture.jsonl"),
                        help="UiCapture JSONL path (default: ui-capture.jsonl)")
    parser.add_argument("--from-start", action="store_true",
                        help="print existing lines before following new ones")
    args = parser.parse_args()
    try:
        follow(args.path, args.from_start)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
