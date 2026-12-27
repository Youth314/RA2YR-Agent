"""Semantic command composition over the thin GameAPI."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Protocol, Sequence

from ra2yr_agent.game_api import (
    Click,
    GameAPI,
    NoUsableMembers,
    PathLoop,
    SequenceReceipt,
    SetMode,
    SetModifiers,
    SetSelection,
    StepFailed,
    Wait,
)

Cell = tuple[int, int]


class ObjectLookup(Protocol):
    """Observed-object access used before a command is compiled.

    A full context also implements ``refresh`` and ``validate``; the methods
    are optional so fake/unit contexts can stay small.
    """

    def cell_of(self, object_id: int) -> Cell: ...

    def refresh(self) -> None: ...

    def validate(self, object_id: int, *, kind: str | None = None,
                 owned: bool = False) -> None: ...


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
    if len(set(result)) != len(result):
        raise ValueError(f"{name} must not contain duplicate ids")
    return result


def _one_target(cell: Cell | None, target_id: int | None) -> None:
    if (cell is None) == (target_id is None):
        raise ValueError("exactly one of cell or target_id is required")
    if target_id is not None and (
            isinstance(target_id, bool) or not isinstance(target_id, int)
            or target_id < 0):
        raise ValueError("target_id must be a nonnegative integer")


class GameCommands:
    """Player-semantic operations built only from GameAPI sequences.

    repair/sell enter a display mode, which the engine uses to clear the unit
    selection; callers must not expect their prior selection to survive.
    path remains experimental until longer paths are rechecked. guard's
    Action is observable, but synthetic Ctrl+Alt does not reproduce the cursor
    icon yet, so its visual semantics stay pending.
    """

    def __init__(self, api: GameAPI, objects: ObjectLookup) -> None:
        self._api = api
        self._objects = objects

    def _refresh(self) -> None:
        refresh = getattr(self._objects, "refresh", None)
        if callable(refresh):
            refresh()

    def _validate(self, ids: Sequence[int], *, kind: str | None = None,
                  owned: bool = False) -> None:
        validate = getattr(self._objects, "validate", None)
        if not callable(validate):
            return
        for object_id in ids:
            validate(object_id, kind=kind, owned=owned)

    def _cell_of(self, object_id: int) -> Cell:
        cell = self._objects.cell_of(object_id)
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError(f"object {object_id} has no usable cell")
        return int(cell[0]), int(cell[1])

    def _survivors(self, ids: Sequence[int], *, kind: str | None,
                   owned: bool) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Split ids into still-visible members and members to drop."""
        kept: list[int] = []
        dropped: list[int] = []
        for object_id in ids:
            try:
                self._validate((object_id,), kind=kind, owned=owned)
            except (ValueError, RuntimeError):
                dropped.append(object_id)
            else:
                kept.append(object_id)
        return tuple(kept), tuple(dropped)

    def _order_ops(self, units: tuple[int, ...], *, cell: Cell | None,
                   target_id: int | None,
                   modifiers: tuple[str, ...]) -> list:
        ops: list = [SetSelection(units)]
        if modifiers:
            ops.append(SetModifiers(
                ctrl="ctrl" in modifiers, alt="alt" in modifiers,
                shift="shift" in modifiers))
        if target_id is not None:
            self._validate((target_id,))
            ops.append(Click(self._cell_of(target_id), object_id=target_id))
        else:
            ops.append(Click(cell))
        return ops

    def _order(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
               target_id: int | None = None,
               modifiers: tuple[str, ...] = (),
               kind: str | None = "units") -> SequenceReceipt:
        units = _ids(unit_ids, "unit_ids")
        if (cell is None) == (target_id is None):
            raise ValueError("exactly one of cell or target_id is required")
        self._refresh()
        units, dropped = self._survivors(units, kind=kind, owned=True)
        if not units:
            raise NoUsableMembers(dropped)
        ops = self._order_ops(units, cell=cell, target_id=target_id,
                              modifiers=modifiers)
        receipt = self._api.sequence(*ops)
        if dropped:
            receipt = replace(receipt, dropped=dropped)
        return receipt

    def move(self, unit_ids: Sequence[int], cell: Cell) -> SequenceReceipt:
        return self._order(unit_ids, cell=cell)

    def force_move(self, unit_ids: Sequence[int], cell: Cell | None = None,
                   target_id: int | None = None) -> SequenceReceipt:
        _one_target(cell, target_id)
        return self._order(unit_ids, cell=cell, target_id=target_id,
                           modifiers=("alt",))

    def attack(self, unit_ids: Sequence[int], target_id: int) -> SequenceReceipt:
        return self._order(unit_ids, target_id=target_id, kind=None)

    def force_attack(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
                     target_id: int | None = None) -> SequenceReceipt:
        _one_target(cell, target_id)
        return self._order(unit_ids, cell=cell, target_id=target_id,
                           modifiers=("ctrl",), kind=None)

    def attack_move(self, unit_ids: Sequence[int], cell: Cell) -> SequenceReceipt:
        return self._order(unit_ids, cell=cell, modifiers=("ctrl", "shift"))

    def guard(self, unit_ids: Sequence[int], *, cell: Cell | None = None,
              target_id: int | None = None) -> SequenceReceipt:
        _one_target(cell, target_id)
        return self._order(unit_ids, cell=cell, target_id=target_id,
                           modifiers=("ctrl", "alt"))

    def _mode_click(self, mode: str, building_ids: Sequence[int]) -> SequenceReceipt:
        buildings = _ids(building_ids, "building_ids")
        self._refresh()
        self._validate(buildings, kind="buildings", owned=True)
        ops: list = [SetMode(mode, True)]
        ops.extend(Click(self._cell_of(b), object_id=b) for b in buildings)
        ops.append(SetMode(mode, False))
        return self._api.sequence(*ops)

    def repair(self, building_ids: Sequence[int], *, on: bool = True) -> SequenceReceipt:
        buildings = _ids(building_ids, "building_ids")
        self._refresh()
        self._validate(buildings, kind="buildings", owned=True)
        row_of = getattr(self._objects, "row_of", None)
        if callable(row_of):
            targets = [building for building in buildings
                       if bool(row_of(building, "buildings").get("being_repaired")) != on]
            if not targets:
                return SequenceReceipt(submitted=False, outcome="no_op",
                                      failed_step=-1, completed_steps=0, error="")
            buildings = targets
        return self._mode_click("repair", buildings)

    def sell(self, building_ids: Sequence[int]) -> SequenceReceipt:
        return self._mode_click("sell", building_ids)

    def set_rally(self, building_id: int, cell: Cell) -> SequenceReceipt:
        buildings = _ids((building_id,), "building_id")
        self._refresh()
        self._validate(buildings, kind="buildings", owned=True)
        return self._api.sequence(SetSelection(buildings), Click(cell))

    def redeploy(self, building_id: int, cell: Cell) -> SequenceReceipt:
        buildings = _ids((building_id,), "building_id")
        self._refresh()
        self._validate(buildings, kind="buildings", owned=True)
        return self._api.sequence(SetSelection(buildings), Click(cell))

    def path(self, unit_ids: Sequence[int], points: Sequence[object], *,
             loop: bool = False) -> SequenceReceipt:
        units = _ids(unit_ids, "unit_ids")
        parsed = [self._path_point(point) for point in points]
        if len(parsed) < 2:
            raise ValueError("a path needs at least two points")
        terminal = [index for index, (_, target, mode) in enumerate(parsed)
                    if mode == "force_attack" and target is None]
        if terminal and terminal[-1] != len(parsed) - 1:
            raise ValueError(
                "a force-attack point on the ground must be the last path point")
        if loop and terminal:
            raise ValueError("a looped path cannot end with a ground force-attack")
        if loop and len(parsed) < 3:
            raise ValueError("a looped path needs at least three points")
        self._refresh()
        self._validate(units, kind="units", owned=True)
        waypoint_check = None
        waypoint_details = None
        waypoint_state = getattr(self._api, "waypoint_state", None)
        if callable(waypoint_state):
            state = waypoint_state()
            if not isinstance(state, Mapping):
                raise ValueError("waypoint check returned no state")
            waypoint_check = dict(state)
            max_points = waypoint_check.get("max_points")
            free_paths = waypoint_check.get("free_paths")
            path_limit = waypoint_check.get("planning_path_limit")
            for name, value in (("max_points", max_points),
                                ("free_paths", free_paths),
                                ("planning_path_limit", path_limit)):
                if (isinstance(value, bool) or not isinstance(value, int) or
                        value < 0):
                    raise ValueError(
                        f"waypoint check returned an invalid {name}")
            waypoint_details = {
                "waypoint_check": waypoint_check,
                "requested_points": len(parsed),
                "requested_loop": bool(loop),
            }
            if free_paths == 0:
                message = (
                    f"all {path_limit} per-house planning paths are in use; "
                    "execute or clear an existing path before adding another")
                return SequenceReceipt(
                    submitted=False, outcome="rejected", failed_step=-1,
                    completed_steps=0, error=message, changed=False,
                    reason="waypoint_limit",
                    details={**waypoint_details, "message": message})
            # A loop needs one remaining point slot to close the path.
            allowed_points = max(0, max_points - (1 if loop else 0))
            if len(parsed) > allowed_points:
                if loop:
                    message = (
                        f"path has {len(parsed)} points; a looped path may "
                        f"contain at most {allowed_points} points (native "
                        f"waypoint limit {max_points})")
                else:
                    message = (
                        f"path has {len(parsed)} points; the native waypoint "
                        f"limit is {max_points}")
                return SequenceReceipt(
                    submitted=False, outcome="rejected", failed_step=-1,
                    completed_steps=0, error=message, changed=False,
                    reason="waypoint_limit",
                    details={**waypoint_details, "message": message})
        ops: list = [SetSelection(units), SetMode("waypoint", True)]
        modifiers = (False, False, False)
        for index, (cell, target, mode) in enumerate(parsed):
            if index:
                # Path nodes appear on the next frame; one frame can race the
                # loop node lookup.
                ops.append(Wait(2))
            wanted = self._path_modifier_flags(mode)
            if wanted != modifiers:
                ops.append(SetModifiers(ctrl=wanted[0], alt=wanted[1],
                                        shift=wanted[2]))
                modifiers = wanted
            ops.append(Click(cell, object_id=target))
        if modifiers != (False, False, False):
            ops.append(SetModifiers())
        if loop:
            ops.append(PathLoop(parsed[0][0]))
        ops.append(SetMode("waypoint", False))
        receipt = self._api.sequence(*ops)
        if waypoint_details is not None:
            receipt = replace(receipt, details=waypoint_details)
        return receipt

    def _path_point(self, point: object) -> tuple[Cell, int | None, str]:
        if isinstance(point, (list, tuple)):
            if len(point) != 2:
                raise ValueError("a path cell must be an (x, y) pair")
            cell = (int(point[0]), int(point[1]))
            target, mode = None, "move"
        elif isinstance(point, Mapping):
            cell = point.get("cell")
            target = point.get("target_id", point.get("target"))
            mode = point.get("mode")
            if (cell is None) == (target is None):
                raise ValueError("each path point needs exactly one of cell or target")
            if target is not None:
                if isinstance(target, bool) or not isinstance(target, int) or target < 0:
                    raise ValueError("path target must be a nonnegative integer id")
                mode = mode or "attack"
                self._validate((target,))
                cell = self._cell_of(target)
            else:
                if (not isinstance(cell, (list, tuple)) or len(cell) != 2 or
                        any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                            for v in cell)):
                    raise ValueError("path cell must be a nonnegative (x, y) pair")
                mode = mode or "move"
                cell = (int(cell[0]), int(cell[1]))
        else:
            raise ValueError("each path point must be a cell pair or a mapping")
        allowed = {"move", "attack", "attack_move", "force_move", "force_attack"}
        if mode not in allowed:
            raise ValueError(f"path mode must be one of {sorted(allowed)}")
        if target is not None and mode not in {"attack", "force_attack", "force_move"}:
            raise ValueError("an object path point supports attack, force_attack or force_move")
        return (int(cell[0]), int(cell[1])), target, mode

    @staticmethod
    def _path_modifier_flags(mode: str) -> tuple[bool, bool, bool]:
        return (mode in {"attack_move", "force_attack"},
                mode == "force_move",
                mode == "attack_move")
