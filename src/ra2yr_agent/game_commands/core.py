"""Semantic command composition over the thin GameAPI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from ra2yr_agent.game_api import (
    Click,
    GameAPI,
    PathLoop,
    SequenceReceipt,
    SetMode,
    SetModifiers,
    SetSelection,
    Wait,
)

Cell = tuple[int, int]


class ObjectLookup(Protocol):
    """Resolve one observed object to its current map cell."""

    def cell_of(self, object_id: int) -> Cell: ...


@dataclass(frozen=True)
class CommandRequest:
    """The unit of work a future frame planner can aggregate."""

    kind: str
    unit_ids: tuple[int, ...]
    cell: Cell | None = None
    target_id: int | None = None
    modifiers: tuple[str, ...] = ()
    mode: str | None = None
    cells: tuple[Cell, ...] = ()


def _ids(values: Sequence[int], name: str) -> tuple[int, ...]:
    result = tuple(values)
    if not result:
        raise ValueError(f"{name} must not be empty")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
           for v in result):
        raise ValueError(f"{name} must contain nonnegative integer ids")
    return result


def _one_target(cell: Cell | None, target_id: int | None) -> None:
    if (cell is None) == (target_id is None):
        raise ValueError("exactly one of cell or target_id is required")
    if target_id is not None and (
            isinstance(target_id, bool) or not isinstance(target_id, int)
            or target_id < 0):
        raise ValueError("target_id must be a nonnegative integer")


class GameCommands:
    """Player-semantic operations built only from GameAPI sequences."""

    def __init__(self, api: GameAPI, objects: ObjectLookup) -> None:
        self._api = api
        self._objects = objects

    def _cell_of(self, object_id: int) -> Cell:
        cell = self._objects.cell_of(object_id)
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError(f"object {object_id} has no usable cell")
        return int(cell[0]), int(cell[1])

    def _order(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
               target_id: int | None = None,
               modifiers: tuple[str, ...] = ()) -> SequenceReceipt:
        units = _ids(unit_ids, "unit_ids")
        if (cell is None) == (target_id is None):
            raise ValueError("exactly one of cell or target_id is required")
        ops: list = [SetSelection(units)]
        if modifiers:
            ops.append(SetModifiers(
                ctrl="ctrl" in modifiers, alt="alt" in modifiers,
                shift="shift" in modifiers))
        if target_id is not None:
            ops.append(Click(self._cell_of(target_id), object_id=target_id))
        else:
            ops.append(Click(cell))
        return self._api.sequence(*ops)

    def move(self, unit_ids: Sequence[int], cell: Cell) -> SequenceReceipt:
        return self._order(unit_ids, cell=cell)

    def force_move(self, unit_ids: Sequence[int], cell: Cell) -> SequenceReceipt:
        return self._order(unit_ids, cell=cell, modifiers=("alt",))

    def attack(self, unit_ids: Sequence[int], target_id: int) -> SequenceReceipt:
        return self._order(unit_ids, target_id=target_id)

    def force_attack(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
                     target_id: int | None = None) -> SequenceReceipt:
        _one_target(cell, target_id)
        return self._order(unit_ids, cell=cell, target_id=target_id,
                           modifiers=("ctrl",))

    def attack_move(self, unit_ids: Sequence[int], cell: Cell) -> SequenceReceipt:
        return self._order(unit_ids, cell=cell, modifiers=("ctrl", "shift"))

    def guard(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
              target_id: int | None = None) -> SequenceReceipt:
        _one_target(cell, target_id)
        return self._order(unit_ids, cell=cell, target_id=target_id,
                           modifiers=("ctrl", "alt"))

    def _mode_click(self, mode: str, building_ids: Sequence[int]) -> SequenceReceipt:
        buildings = _ids(building_ids, "building_ids")
        ops: list = [SetMode(mode, True)]
        ops.extend(Click(self._cell_of(b), object_id=b) for b in buildings)
        ops.append(SetMode(mode, False))
        return self._api.sequence(*ops)

    def repair(self, building_ids: Sequence[int]) -> SequenceReceipt:
        return self._mode_click("repair", building_ids)

    def sell(self, building_ids: Sequence[int]) -> SequenceReceipt:
        return self._mode_click("sell", building_ids)

    def set_rally(self, building_id: int, cell: Cell) -> SequenceReceipt:
        buildings = _ids((building_id,), "building_id")
        return self._api.sequence(SetSelection(buildings), Click(cell))

    def path(self, unit_ids: Sequence[int], points: Sequence[Cell], *,
             loop: bool = False) -> SequenceReceipt:
        units = _ids(unit_ids, "unit_ids")
        cells = tuple(points)
        if len(cells) < 2:
            raise ValueError("a path needs at least two points")
        ops: list = [SetSelection(units), SetMode("waypoint", True)]
        for index, point in enumerate(cells):
            if index:
                ops.append(Wait(1))
            ops.append(Click(point))
        if loop:
            if len(cells) < 3:
                raise ValueError("a looped path needs at least three points")
            ops.append(PathLoop(cells[0]))
        ops.append(SetMode("waypoint", False))
        return self._api.sequence(*ops)
