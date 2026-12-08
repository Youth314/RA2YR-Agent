"""Baseline end-to-end scenario executed inside ``game_python``.

``scripts/e2e_match.py`` submits this file as code, so ``game`` is a global.
The scenario requires an in-game seat, picks one movable owned unit, moves it
two cells east through the UI action layer, and polls until the observed cell
changes. A failure raises; the summary is printed as JSON.
"""

import json


def _cell(unit):
    position = unit.get("position") or {}
    return (int(position["cell_x"]), int(position["cell_y"]))


info = game.observe.game_info()
if int(info.get("stage", -1)) != 2:  # GameStage.IN_GAME
    raise SystemExit(f"seat is not in game: stage={info.get('stage')!r}")

rows = game.observe.units(owner="self", fields=["*"]).get("units", [])
mobile = [unit for unit in rows
          if unit.get("visible") and not unit.get("deployed")
          and not unit.get("inside_transport") and unit.get("position")]
if not mobile:
    raise SystemExit(f"no movable owned unit; units={len(rows)}")

unit = mobile[0]
start = _cell(unit)
target = (start[0] + 2, start[1])
receipt = game.commands.move([unit["id"]], target)
# Poll for the cell change instead of assuming a fixed speed: a construction
# vehicle crosses a cell boundary slowly, and the game speed is configurable.
finish = start
for _ in range(60):
    game.clock.wait_frames(10, timeout=30)
    after = game.observe.units(id=unit["id"], owner="self", fields=["*"]).get("units", [])
    if not after:
        raise SystemExit(f"unit {unit['id']} vanished after the move")
    finish = _cell(after[0])
    if finish != start:
        break
print(json.dumps({
    "unit": unit["id"],
    "type": unit.get("type_name"),
    "from": start,
    "target": target,
    "to": finish,
    "moved": finish != start,
    "receipt": receipt if isinstance(receipt, dict) else str(receipt),
}, ensure_ascii=False))
if finish == start:
    raise SystemExit(f"unit {unit['id']} did not move from {start}")
