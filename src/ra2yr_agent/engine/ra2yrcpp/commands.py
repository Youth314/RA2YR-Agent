"""Write-side RA2YRCpp game commands.

Every command here drives the local player's own units and structures, so all
of them run inside the game loop through the persistent connection. The HTTP
transport is request/response only and drops asynchronous results.
"""

from __future__ import annotations

from typing import Any, Sequence

from .async_client import RA2YRCppAsyncClient
from .client import RA2YRCppClient, RA2YRCppError

#: Bytes per logical map cell.
CELL_SIZE = 256


class UiSequenceError(RA2YRCppError):
    """A UI sequence stopped at a known step."""

    def __init__(self, step: int, message: str) -> None:
        super().__init__(f"UI sequence failed at step {step}: {message}")
        self.step = step
        self.message = message


class RA2YRCppGameCommands:
    def __init__(self, client: RA2YRCppClient | None = None,
                 async_client: RA2YRCppAsyncClient | None = None) -> None:
        self.client = client or RA2YRCppClient()
        self.proto = self.client._proto
        self._async_client = async_client

    @property
    def async_client(self) -> RA2YRCppAsyncClient:
        if self._async_client is None:
            self._async_client = RA2YRCppAsyncClient(
                host=self.client.host, port=self.client.port,
                timeout=max(self.client._timeout, 30.0))
        return self._async_client

    def unit_order(self, *, pointers: Sequence[int], action: str,
                   target_pointer: int | None = None,
                   cell: tuple[int, int] | None = None,
                   allow_partial: bool = False) -> dict[str, Any]:
        """Wait for the game-loop dispatch receipt, not the mission outcome.

        ``allow_partial`` asks the game loop to report unusable source
        addresses instead of failing the whole batch. The returned mapping
        names those addresses; every other requested address was dispatched.
        """
        request = self.proto.commands_game.UnitOrder()
        request.object_addresses.extend(pointers)
        request.action = getattr(self.proto.ra2yr, f"UNIT_ACTION_{action.upper()}")
        request.allow_partial = bool(allow_partial)
        if target_pointer is not None:
            request.target_object = target_pointer
        if cell is not None:
            request.coordinates.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
            request.coordinates.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "unit order submission is unknown: missing game-loop receipt; "
                "do not automatically retry")
        return {"rejected": [int(address) for address in
                             getattr(response, "rejected_addresses", ())]}

    def ui_sidebar_cameo(self, *, tab: int, item_type: int = -1,
                         item_index: int = -1, right_click: bool = False,
                         shift: bool = False,
                         all_pages: bool = False) -> dict[str, Any]:
        """List or click a sidebar cameo by AbstractType/ItemIndex."""
        request = self.proto.commands_game.UiSidebarCameo(
            tab=int(tab), item_type=int(item_type), item_index=int(item_index),
            right_click=bool(right_click), shift=bool(shift),
            all_pages=bool(all_pages))
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "sidebar cameo submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted),
                "clicked": bool(response.clicked),
                "available": list(response.available)}

    def ui_superweapon(self, *, index: int, cell: tuple[int, int],
                       object_address: int | None = None) -> dict[str, Any]:
        """Click a SuperWeaponType target; index is the 0..11 type enum."""
        request = self.proto.commands_game.UiSuperweapon(
            index=int(index), cell_x=int(cell[0]), cell_y=int(cell[1]))
        if object_address is not None:
            request.has_object = True
            request.object_address = int(object_address)
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI superweapon submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted),
                "fired": bool(response.fired)}

    def ui_place_building(self, *, object_address: int,
                          cell: tuple[int, int]) -> dict[str, Any]:
        """Start placement and dispatch the placement click."""
        request = self.proto.commands_game.UiPlaceBuilding(
            object_address=int(object_address), cell_x=int(cell[0]),
            cell_y=int(cell[1]))
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI placement submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted),
                "placed": bool(response.placed)}

    def ui_sidebar_tab(self, *, tab: int) -> dict[str, Any]:
        """Switch the sidebar's active tab through the game UI."""
        request = self.proto.commands_game.UiSidebarTab(tab=int(tab))
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI sidebar-tab submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted)}

    def ui_right_click(self) -> dict[str, Any]:
        """Dispatch a right-click through the game UI handler."""
        request = self.proto.commands_game.UiRightClick()
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI right-click submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted),
                "clicked": bool(response.clicked)}

    def ui_command(self, *, name: str, wwkey: int = 0) -> dict[str, Any]:
        """Execute a named game CommandClass through its normal path."""
        request = self.proto.commands_game.UiCommand(
            name=str(name), wwkey=int(wwkey))
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI command submission is unknown: missing game-loop receipt; "
                "do not automatically retry")
        return {"submitted": bool(response.submitted),
                "executed": bool(response.executed),
                "available": list(response.available)}

    def ui_select(self, *, object_addresses: Sequence[int]) -> dict[str, Any]:
        """Apply an exact selection set through the game UI primitives."""
        request = self.proto.commands_game.UiSelect()
        request.object_addresses.extend(int(v) for v in object_addresses)
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI selection submission is unknown: missing game-loop "
                "receipt; do not automatically retry")
        return {"submitted": bool(response.submitted),
                "changed": bool(response.changed)}

    def ui_click(self, *, cell: tuple[int, int],
                 object_address: int | None = None) -> dict[str, Any]:
        """Dispatch one left click with an already resolved cell/object."""
        request = self.proto.commands_game.UiClick(
            cell_x=int(cell[0]), cell_y=int(cell[1]))
        if object_address is not None:
            request.has_object = True
            request.object_address = int(object_address)
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI click submission is unknown: missing game-loop receipt; "
                "do not automatically retry")
        return {
            "submitted": bool(response.submitted),
            "clicked": bool(response.clicked),
        }

    def ui_click_cell(self, *, x: int, y: int) -> dict[str, Any]:
        """Dispatch a ground click through the game UI handler."""
        return self.ui_click(cell=(x, y))

    def ui_click_object(self, *, object_address: int,
                        cell: tuple[int, int]) -> dict[str, Any]:
        """Dispatch an object click through the game UI handler."""
        return self.ui_click(cell=cell, object_address=object_address)

    def ui_sequence(self, *, operations: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Apply explicit state operations and clicks in one game-loop turn."""
        protos = self.proto.commands_game
        modes = {
            "repair": protos.UI_MODE_REPAIR,
            "sell": protos.UI_MODE_SELL,
            "waypoint": protos.UI_MODE_WAYPOINT,
            "beacon": protos.UI_MODE_BEACON,
        }
        request = protos.UiSequence()
        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise ValueError(f"operation {index} must be an object")
            kind = operation.get("op")
            item = request.operations.add()
            if kind == "set_selection":
                unique_ids = operation.get("object_unique_ids")
                if unique_ids is not None:
                    if not isinstance(unique_ids, (list, tuple)):
                        raise ValueError(f"operation {index} needs object_unique_ids")
                    item.set_selection.object_unique_ids.extend(
                        int(v) for v in unique_ids)
                else:
                    addresses = operation.get("object_addresses")
                    if not isinstance(addresses, (list, tuple)):
                        raise ValueError(f"operation {index} needs object_addresses")
                    item.set_selection.object_addresses.extend(
                        int(v) for v in addresses)
            elif kind == "set_mode":
                name = operation.get("mode")
                if name not in modes:
                    raise ValueError(f"operation {index} has unknown mode: {name}")
                item.set_mode.mode = modes[name]
                item.set_mode.on = bool(operation.get("on"))
            elif kind == "set_modifiers":
                item.set_modifiers.ctrl = bool(operation.get("ctrl"))
                item.set_modifiers.alt = bool(operation.get("alt"))
                item.set_modifiers.shift = bool(operation.get("shift"))
            elif kind == "wait":
                frames = operation.get("frames", 1)
                if isinstance(frames, bool) or not isinstance(frames, int) or frames < 1:
                    raise ValueError(f"operation {index} needs frames >= 1")
                item.wait.frames = frames
            elif kind == "path_loop":
                cell = operation.get("cell")
                if (not isinstance(cell, tuple) or len(cell) != 2 or
                        any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                            for v in cell)):
                    raise ValueError(f"operation {index} needs a nonnegative cell")
                item.path_loop.cell_x = int(cell[0])
                item.path_loop.cell_y = int(cell[1])
            elif kind == "click":
                cell = operation.get("cell")
                if (not isinstance(cell, tuple) or len(cell) != 2 or
                        any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                            for v in cell)):
                    raise ValueError(f"operation {index} needs a nonnegative cell")
                item.click.cell_x = int(cell[0])
                item.click.cell_y = int(cell[1])
                unique_id = operation.get("object_unique_id")
                if unique_id is not None:
                    item.click.object_unique_id = int(unique_id)
                else:
                    address = operation.get("object_address")
                    if address is not None:
                        item.click.has_object = True
                        item.click.object_address = int(address)
            else:
                raise ValueError(f"operation {index} has unknown op: {kind}")
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "UI sequence submission is unknown: missing game-loop receipt; "
                "do not automatically retry")
        if response.failed_step >= 0 or response.outcome == "failed":
            raise UiSequenceError(
                int(response.failed_step), str(response.error or "unknown error"))
        return {"submitted": bool(response.submitted),
                "failed_step": int(response.failed_step),
                "error": str(response.error),
                "outcome": str(response.outcome),
                "completed_steps": int(response.completed_steps),
                "last_action": int(response.last_action)}

    def ui_waypoint_check(self) -> dict[str, Any]:
        """Read native planning-path capacity for the local player's house."""
        request = self.proto.commands_game.UiWaypointCheck()
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "waypoint check submission is unknown: missing game-loop receipt")
        return {
            "max_points": int(response.max_points),
            "planning_path_limit": int(response.planning_path_limit),
            "used_paths": int(response.used_paths),
            "free_paths": int(response.free_paths),
            "selected_path_index": int(response.selected_path_index),
            "selected_path_points": int(response.selected_path_points),
            "selected_path_current_index": int(
                response.selected_path_current_index),
            "selected_can_add": bool(response.selected_can_add),
            "can_start_path": bool(response.can_start_path),
        }

    def set_building_repair(self, *, pointers: Sequence[int], on: bool) -> None:
        """Apply an explicit repair state; healing and billing continue afterwards."""
        request = self.proto.commands_game.BuildingRepair()
        request.object_addresses.extend(pointers)
        request.on = bool(on)
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "repair state submission is unknown: missing game-loop receipt; "
                "do not automatically retry")

    def set_primary_factory(self, *, pointer: int) -> None:
        """Ask the engine to make one building its line's primary factory."""
        request = self.proto.commands_game.SetPrimaryFactory()
        request.object_address = pointer
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "primary factory submission is unknown: missing game-loop receipt; "
                "do not automatically retry")

    def set_rally_point(self, *, pointer: int, cell: tuple[int, int]) -> None:
        """Ask the engine to move one factory's rally point; the building's Focus is projected back as rally_point."""
        request = self.proto.commands_game.SetRallyPoint()
        request.object_address = pointer
        request.coordinates.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
        request.coordinates.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "rally point submission is unknown: missing game-loop receipt; "
                "do not automatically retry")

    def launch_superweapon(self, *, superweapon: int, cell: tuple[int, int]) -> bool:
        """Dispatch a power at a cell; multiplayer only enqueues the event."""
        request = self.proto.commands_game.LaunchSuperweapon()
        request.superweapon = superweapon
        request.coordinates.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
        request.coordinates.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "superweapon launch is unknown: missing game-loop receipt; "
                "do not automatically retry")
        return bool(response.launched)

    def launch_chronosphere(self, *, source: tuple[int, int],
                            destination: tuple[int, int]) -> dict[str, bool]:
        """Submit both phases once; a missing or partial receipt is never retried."""
        request = self.proto.commands_game.LaunchChronosphere()
        for coords, cell in ((request.source, source), (request.destination, destination)):
            coords.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
            coords.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        response = self.async_client.execute(request)
        if not response.submitted or not response.source_activated \
                or not response.destination_dispatched:
            raise RA2YRCppError(
                "chronosphere submission is partial or unknown: missing stage receipt; "
                "re-read state and do not automatically retry")
        return {"source_activated": True, "destination_dispatched": True}

    def production_control(self, *, action: str, line: str | None = None,
                           pointer: int = 0, array_index: int = 0,
                           abstract_type: int = 0, count: int = 1,
                           queue: bool = True) -> Any:
        """Submit one production action and return the engine's verdict."""
        message = self.proto.production.ProductionControl
        try:
            message_action = getattr(message, f"ACTION_{action.upper()}")
        except AttributeError as exc:
            raise ValueError(f"unknown production action: {action}") from exc
        request = message(action=message_action, count=count, queue=queue)
        if line is not None:
            try:
                request.line = getattr(message, f"LINE_{line.upper()}")
            except AttributeError as exc:
                raise ValueError(f"unknown production line: {line}") from exc
        if pointer:
            request.object_type.pointer_self = pointer
            request.object_type.array_index = array_index
            request.object_type.type = abstract_type
        return self.async_client.execute(request)

    def place_beacon(self, *, cell: tuple[int, int]) -> dict[str, Any]:
        """Ask the engine to place one beacon; the receipt names the filled slot."""
        request = self.proto.commands_game.PlaceBeacon()
        request.coordinates.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
        request.coordinates.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        response = self.async_client.execute(request)
        if not response.submitted or response.slot < 0:
            raise RA2YRCppError(
                "beacon placement is unknown: missing game-loop receipt; "
                "do not automatically retry")
        return {"slot": int(response.slot)}

    def remove_beacon(self, *, slot: int) -> None:
        """Delete one beacon by slot; the engine removes the selected beacon."""
        request = self.proto.commands_game.RemoveBeacon()
        request.slot = slot
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "beacon removal is unknown: missing game-loop receipt; "
                "do not automatically retry")

    def set_beacon_text(self, *, slot: int, text: str) -> None:
        """Replace one beacon's text; the engine broadcasts it to the other seats."""
        request = self.proto.commands_game.SetBeaconText()
        request.slot = slot
        request.text = text
        response = self.async_client.execute(request)
        if not response.submitted:
            raise RA2YRCppError(
                "beacon text submission is unknown: missing game-loop receipt; "
                "do not automatically retry")

    def place_query(self, *, house_pointer: int, type_pointer: int,
                    cells: Sequence[tuple[int, int]]) -> dict[str, Any]:
        """Ask the engine which candidate cells accept the building and why."""
        request = self.proto.commands_yr.PlaceQuery()
        request.house_class = house_pointer
        request.type_class = type_pointer
        for cell_x, cell_y in cells:
            corner = request.coordinates.add()
            corner.x = cell_x * CELL_SIZE + CELL_SIZE // 2
            corner.y = cell_y * CELL_SIZE + CELL_SIZE // 2
            corner.z = 0
        response = self.async_client.execute(request)
        verdicts = [{
            "cell": {"x": int(v.cell.x) // CELL_SIZE, "y": int(v.cell.y) // CELL_SIZE},
            "proximity": bool(v.proximity),
            "proximity_extra": bool(v.proximity_extra),
            "can_place": bool(v.can_place),
            "reason": str(v.reason),
            "cells": [{
                "cell": {"x": int(f.cell.x) // CELL_SIZE,
                         "y": int(f.cell.y) // CELL_SIZE},
                "shrouded": bool(f.shrouded),
                "green": bool(f.green),
                "can_exist": bool(f.can_exist),
                "reason": str(f.reason),
            } for f in v.foundation],
        } for v in response.verdicts]
        legal = [(int(c.x) // CELL_SIZE, int(c.y) // CELL_SIZE)
                 for c in response.coordinates]
        return {"legal": legal, "verdicts": verdicts}

    def place_building(self, *, building: Any, pointer: int,
                       cell: tuple[int, int]) -> Any:
        """Place one completed building at the given cell."""
        request = self.proto.commands_game.PlaceBuilding()
        request.building.CopyFrom(building)
        request.building.pointer_self = pointer
        request.coordinates.x = cell[0] * CELL_SIZE + CELL_SIZE // 2
        request.coordinates.y = cell[1] * CELL_SIZE + CELL_SIZE // 2
        request.coordinates.z = 0
        return self.async_client.execute(request)
