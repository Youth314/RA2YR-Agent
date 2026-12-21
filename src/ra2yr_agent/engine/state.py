"""Readable current-state projection; transport addresses stay internal."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

from .observations import (QueryValidationError, UNIT_TYPES,
                           _cell_coordinates, visible_object_addresses)
from .shroud import cell_visible as _shroud_visible
from .unit_names import UNIT_NAMES_ZH


class GameStage(IntEnum):
    NONE = 0
    LOADING = 1
    IN_GAME = 2
    EXIT_GAME = 3


class Veterancy(IntEnum):
    """Semantic ranks, not a conversion of the engine's raw experience value."""

    RECRUIT = 0
    VETERAN = 1
    ELITE = 2


#: SessionClass::GameMode; unknown values stay null rather than guessing.
GAME_MODES = {0: "campaign", 3: "lan", 4: "internet", 5: "skirmish"}

#: SuperWeaponType values the game shows to every player in the HUD. The engine
#: stores support skills as the same type; those remain visible only to the owner.
GLOBAL_SUPERWEAPON_TYPES = frozenset({0, 1, 2, 3, 4, 7, 9})


class Mission(IntEnum):
    NONE = -1
    SLEEP = 0
    ATTACK = 1
    MOVE = 2
    QUEUED_MOVE = 3
    RETREAT = 4
    GUARD = 5
    STICKY = 6
    ENTER = 7
    CAPTURE = 8
    EATEN = 9
    HARVEST = 10
    AREA_GUARD = 11
    RETURN = 12
    STOP = 13
    AMBUSH = 14
    HUNT = 15
    UNLOAD = 16
    SABOTAGE = 17
    CONSTRUCTION = 18
    SELLING = 19
    REPAIR = 20
    RESCUE = 21
    MISSILE = 22
    HARMLESS = 23
    OPEN = 24
    PATROL = 25
    PARADROP_APPROACH = 26
    PARADROP_OVERFLY = 27
    WAIT = 28
    ATTACK_MOVE = 29
    SPYPLANE_APPROACH = 30
    SPYPLANE_OVERFLY = 31


def _enum_or_none(enum: type[IntEnum], value: int) -> IntEnum | None:
    try:
        return enum(value)
    except ValueError:
        return None


def _beacons(state: Any) -> list[dict[str, Any]]:
    """Beacons the local seat may act on: its own and its allies'.

    Every client stores every beacon, including enemy ones the engine refuses to
    draw, so an unfiltered list would leak positions the game hides.
    """
    rows = []
    for item in getattr(state, "beacons", ()):
        mine = bool(getattr(item, "mine", False))
        allied = bool(getattr(item, "allied", False))
        if not (mine or allied):
            continue
        rows.append({
            "slot": item.slot,
            "cell_x": item.cell_x,
            "cell_y": item.cell_y,
            "cell_z": item.cell_z,
            "owner_index": item.owner_index,
            "mine": mine,
            "allied": allied,
            # An empty string is a beacon without a message, not missing data.
            "text": item.text,
        })
    return rows


def _house_color(house) -> dict[str, int] | None:
    color = getattr(house, "color", None)
    if color is None:
        return None
    try:
        return {"r": int(color.r), "g": int(color.g), "b": int(color.b)}
    except (AttributeError, TypeError, ValueError):
        return None


def _house_color_scheme(house) -> int | None:
    value = getattr(house, "color_scheme", None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _superweapons(house) -> list[dict[str, Any]]:
    """Project powers the local seat may see.

    The six HUD superweapons are public, including their charge state; support
    skills are only shown to their owner.
    """
    local = bool(getattr(house, "current_player", False))
    rows = []
    for item in getattr(house, "superweapons", ()):
        if not item.granted:
            continue
        if not local and item.type not in GLOBAL_SUPERWEAPON_TYPES:
            continue
        rows.append({
            "type": item.type,
            "id": item.id or None,
            "charged": item.charged,
            "on_hold": item.on_hold,
            "charge_remaining_frames": item.charge_remaining_frames,
            "recharge_frames": item.recharge_frames,
        })
    return rows


def project_object_row(obj: Any, kind: str, type_info: Any,
                       owner: int | None, player_id: int,
                       cell: tuple[int, int]) -> dict[str, Any]:
    """Build one public object row; shared by full snapshots and diffs."""
    key = "buildings" if obj.object_type == 6 else "units"
    name = type_name(type_info.name if type_info is not None else "", obj.object_type)
    row = {
        "unique_id": int(getattr(obj, "unique_id", 0) or obj.pointer_self),
        "type_name": name,
        "type_id": getattr(type_info, "id", None) if type_info is not None else None,
        "owner_house_id": owner,
        "is_mine": owner == player_id if owner is not None else None,
        "health": {
            "current": obj.health,
            "maximum": type_info.strength if type_info is not None and type_info.strength > 0 else None,
        },
        "position": {
            "x": obj.coordinates.x,
            "y": obj.coordinates.y,
            "z": obj.coordinates.z,
            "cell_x": cell[0],
            "cell_y": cell[1],
        },
    }
    if key == "units":
        row["type_name_zh"] = type_name_zh(name, obj.object_type)
        row["mission"] = _enum_or_none(Mission, obj.current_mission)
        row["veterancy"] = _enum_or_none(Veterancy, obj.veterancy)
        row["passengers"] = {
            "current": obj.passengers if obj.passengers >= 0 else None,
            "maximum": obj.max_passengers if obj.max_passengers >= 0 else None,
        }
        row["inside_transport"] = bool(obj.in_transport)
        row["passenger_types"] = _passenger_types(obj, row["is_mine"])
        row["weapon"] = current_weapon(obj, type_info)
        row["target"] = target_of(obj)
        row["deployed"] = bool(getattr(obj, "deployed", False))
        row["deploying"] = bool(getattr(obj, "deploying", False))
        if row["is_mine"] is not True:
            row["mission"] = None
            row["veterancy"] = None
            row["passengers"] = {"current": None, "maximum": None}
    else:
        row["garrison"] = {
            "current": obj.occupants if obj.occupants >= 0 else None,
            "maximum": obj.max_occupants if obj.max_occupants >= 0 else None,
        }
        row["being_repaired"] = bool(obj.being_repaired)
        row["is_primary_factory"] = bool(obj.is_primary_factory)
        row["can_be_primary_factory"] = bool(getattr(obj, "can_be_primary_factory", False))
        # The engine keeps a building's rally point in TechnoClass::Focus
        # and applies it through an asynchronous ARCHIVE event, so this read
        # can lag the command by a frame. -1 means no cell focus, not "no
        # rally point": a factory may create a default one on its own.
        rally_x = getattr(obj, "rally_x", -1)
        rally_y = getattr(obj, "rally_y", -1)
        row["rally_point"] = (
            {"x": rally_x, "y": rally_y}
            if rally_x >= 0 and rally_y >= 0 else None)
        if row["is_mine"] is not True:
            row["garrison"] = {"current": None, "maximum": None}
            row["being_repaired"] = None
            row["is_primary_factory"] = None
            row["can_be_primary_factory"] = None
            row["rally_point"] = None
    return row


def project_state(
    state: Any, map_data: Any | None, *, type_catalog: Any = (),
) -> tuple[dict[str, Any], dict[str, Any], list[tuple[int, str, dict[str, Any]]]]:
    """Project global/player metadata and visible object rows for one refresh."""
    stage = _enum_or_none(GameStage, state.stage)
    if stage is None:
        raise QueryValidationError(f"unknown game stage: {state.stage}")
    game_info: dict[str, Any] = {
        "stage": stage, "frame": state.current_frame, "players": [],
        "game_mode": GAME_MODES.get(getattr(state, "game_mode", 0)),
        "unavailable_fields": ["players.start_position", "players.start_cell", "players.team"],
    }
    player_state: dict[str, Any] = {"stage": stage, "frame": state.current_frame,
                                    "player": None, "beacons": []}
    observed: list[tuple[int, str, dict[str, Any]]] = []
    if stage != GameStage.IN_GAME:
        game_info["match_scores"] = _match_scores(state)
        return game_info, player_state, observed
    game_info["players"] = [{
        "house_id": house.array_index,
        "name": house.name or None,
        "country_id": house.faction or None,
        "alive": not house.defeated,
        "defeated": house.defeated,
        "current_player": house.current_player,
        "start_credits": (getattr(house, "start_credits", -1)
                          if getattr(house, "start_credits", -1) >= 0 else None),
        "is_human_player": bool(getattr(house, "is_human_player", False)),
        "color": _house_color(house),
        "color_scheme": _house_color_scheme(house),
        # The six HUD superweapons are public; support skills are local-only.
        "superweapons": _superweapons(house),
        "start_position": None, "start_cell": None, "team": None,
    } for house in state.houses]
    players = [house for house in state.houses if house.current_player]
    if len(players) != 1 or not players[0].self:
        raise QueryValidationError("current player house is not uniquely identified")
    if map_data is None or map_data.width <= 0 or map_data.height <= 0 or not map_data.cells:
        raise QueryValidationError("map observation data are not ready")
    player = players[0]
    player_state["player"] = {
        "house_id": player.array_index,
        "name": player.name or None,
        "country_id": player.faction or None,
        "money": player.money,
        "power": {"output": player.power_output, "drain": player.power_drain},
        "start_credits": (getattr(player, "start_credits", -1)
                          if getattr(player, "start_credits", -1) >= 0 else None),
        "is_human_player": bool(getattr(player, "is_human_player", False)),
        "defeated": player.defeated,
    }
    # Beacons are per-seat UI state, so they belong to the local player block
    # and not to the public house roster.
    player_state["beacons"] = _beacons(state)
    houses = {house.self: house.array_index for house in state.houses if house.self}
    types = {item.pointer_self: item for item in type_catalog if item.pointer_self}
    types.update({item.pointer_self: item for item in state.object_types if item.pointer_self})
    visible_addresses = visible_object_addresses(map_data)
    for obj in state.objects:
        if obj.object_type not in UNIT_TYPES and obj.object_type != 6:
            continue
        if not obj.on_map or obj.in_limbo or not obj.HasField("coordinates"):
            continue
        if obj.health <= 0:
            # A zero-health object is already destroyed; it can linger one
            # frame before the engine removes it.
            continue
        cell = _cell_coordinates(map_data, obj.coordinates.x, obj.coordinates.y)
        if cell is None:
            continue
        visible = _shroud_visible(map_data, cell[0], cell[1])
        if obj.object_type == 6:
            visible = visible or obj.pointer_self in visible_addresses
        engine_visibility = int(getattr(obj, "visibility", 0) or 0)
        if engine_visibility == 1:
            visible = True
        elif engine_visibility == 2:
            visible = False
        owner = houses.get(obj.pointer_house)
        # Own units and structures are always drawn for their owner. The map's
        # Mapped bitmap can lag or omit the cell under an own object; filtering
        # own objects by it would drop a visible unit from queries.
        if owner is not None and owner == player.array_index:
            visible = True
        if not visible:
            continue
        key = "buildings" if obj.object_type == 6 else "units"
        type_info = types.get(obj.pointer_technotypeclass)
        row = project_object_row(obj, key, type_info, owner,
                                 player.array_index, cell)
        observed.append((obj.pointer_self, key, row))
    game_info["match_scores"] = _match_scores(state)
    return game_info, player_state, observed


# Keys are vanilla Rules Name descriptions, not INI IDs or localization keys.
_BUILDING_ENGLISH_NAMES = {
    "Allied Prism Cannon": "Allied Prism Tower",
    "Allied Pill Box": "Allied Pillbox",
    "Allied Patriot Missile": "Allied Patriot Missile System",
    "Allied Chrono Sphere": "Allied Chronosphere",
    "Allied Weather Controller": "Allied Weather Control Device",
    "Allied SpySat Uplink": "Allied Spy Satellite Uplink",
    "Yuri Puppet Master": "Yuri Psychic Dominator",
    "Yuri Bio Reactor": "Yuri Bio-Reactor",
}
_CIVILIANS = frozenset({
    "Civilian", "Civilian Texan A", "Civilian Texan B", "Civilian Texan C",
    "Civilian Baseball Player", "Civilian Beach Fat Male", "Civilian Beach Female",
    "Civilian Beach Thin Male", "Civilian Snow Fat Male", "Civilian Snow Female",
    "Civilian Snow Thin Male",
})
_CIVILIAN_BUILDINGS = frozenset({"Building", "ZZZ Building"})


def _match_scores(state: Any) -> dict[str, Any] | None:
    """Score screen totals, which the game only builds after a match ends."""
    rows = list(getattr(state, "match_scores", ()))
    if not rows:
        return None
    return {"winner_index": state.match_scores_winner,
            "players": [{"name": row.name, "color_scheme": row.color_scheme,
                         "alive": bool(row.alive), "kills": row.kills,
                         "lost": row.lost, "built": row.built,
                         "score": row.score} for row in rows]}


def target_of(obj: Any) -> dict[str, Any] | None:
    """What this unit is attacking, as the engine records it.

    The engine keeps a bare pointer: a map cell for ground attacks, otherwise an
    object. Only the kind and identity travel further; the pointer is resolved
    against the observation pool by the caller.
    """
    pointer = int(getattr(obj, "pointer_target", 0) or 0)
    if not pointer:
        return None
    target = getattr(obj, "target", None)
    if target is None:
        return None
    rtti = int(getattr(target, "m_rtti", 0) or 0)
    identifier = int(getattr(target, "m_id", 0) or 0)
    if rtti == 11:
        return {"kind": "cell", "x": identifier % 1000, "y": identifier // 1000}
    return {"kind": "object", "pointer": pointer}


def _passenger_types(obj: Any, is_mine: bool | None) -> list[dict[str, Any]] | None:
    """Passenger composition, only when it is the local player's transport.

    A list that does not match the reported count is withheld: a partial list
    would misstate what the transport carries.
    """
    if is_mine is not True or getattr(obj, "max_passengers", 0) <= 0:
        return None
    details = getattr(obj, "passenger_details", ())
    if len(details) != getattr(obj, "passengers", 0):
        return None
    return [{"type_name": type_name(row.type_name, row.object_type),
             "type_name_zh": type_name_zh(type_name(row.type_name, row.object_type),
                                          row.object_type)} for row in details]


def current_weapon(obj: Any, type_info: Any) -> dict[str, Any] | None:
    """Read the engine's weapon slot for units that really switch weapons.

    Plain units select a weapon per target, so their slot number is not a state
    worth publishing; only turreted and gattling units keep a stable index.
    """
    if type_info is None:
        return None
    if not (getattr(type_info, "turret_count", 0) > 0
            or getattr(type_info, "is_gattling", False)):
        return None
    slots = getattr(type_info, "weapons", ())
    if getattr(obj, "veterancy", -1) == 2:
        elite = getattr(type_info, "elite_weapons", ())
        slots = elite if elite else slots
    index = getattr(obj, "current_weapon_index", -1)
    if index == -1:
        index = 0
    match = next((slot for slot in slots if slot.index == index), None)
    if match is None:
        return None
    return {"index": index, "id": match.id, "name": match.name}


def type_name(raw_name: str, object_type: int) -> str | None:
    """Normalize known English descriptions; unknown names remain unchanged.

    Upstream exports AbstractTypeClass.Name, not ID or the localized UIName.
    Display-name merging never determines ownership or action eligibility.
    """
    name = raw_name.strip()
    if not name:
        return None
    if object_type == 15 and name in _CIVILIANS:
        return "Civilian"
    if object_type == 6 and name in _CIVILIAN_BUILDINGS:
        return "Civilian Building"
    if object_type == 6:
        return _BUILDING_ENGLISH_NAMES.get(name, name)
    return name


def type_name_zh(name: str | None, object_type: int) -> str | None:
    """Translate known unit labels; never infer identity from an INI-like code."""
    if name is None:
        return None
    if object_type == 15 and name == "Civilian":
        return "平民"
    if object_type in UNIT_TYPES:
        return UNIT_NAMES_ZH.get(name)
    if object_type == 6 and name == "Civilian Building":
        return "民用建筑"
    return None
