"""Event-driven Actions: they turn game facts into model-facing notices.

These Actions are not tools. They declare which game events they care about and
decide what the model should be told, so notification policy lives next to the
event it concerns instead of inside the transport.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.actions.base import Action
from ra2yr_agent.mcp.event_catalog import event_perception

#: Game event published when the local player's building finishes and waits for
#: placement. The engine emits one record per completed building.
BUILDING_READY = "building_ready_to_place"
#: Game event published when a unit product finishes in its factory.
UNIT_READY = "unit_ready"

#: Fields worth showing the model; anything else stays in the log only.
NOTICE_FIELDS = ("type_id", "type_name", "line", "house_id")
#: Fields that are identifiers or counts rather than measurements.
INTEGER_FIELDS = ("house_id", "match_id", "power_output", "power_drain",
                  "cell_x", "cell_y", "type", "money", "factory_count",
                  "old_house_id", "new_house_id", "owner_house_id",
                  "infiltrator_house_id", "sw_type", "list_index")
UNIT_LOST_FIELDS = ("house_id", "type_id", "type_name", "kind", "cell_x", "cell_y")
PLAYER_DEFEATED_FIELDS = ("house_id", "is_local")
MATCH_FIELDS = ("match_id", "stage", "house_id", "result")
POWER_FIELDS = ("house_id", "power_output", "power_drain")
INSUFFICIENT_FUNDS_FIELDS = ("house_id", "money", "factory_count")
#: An own object under attack; the game never tells us who attacked it.
ATTACK_FIELDS = ("house_id", "type_id", "type_name", "cell_x", "cell_y")
HARVESTER_FIELDS = (*ATTACK_FIELDS, "kind")
DESTROYED_FIELDS = ATTACK_FIELDS
#: An own superweapon or skill that just finished charging.
SUPERWEAPON_FIELDS = ("house_id", "type", "id")
#: The radar event that names a superweapon's effect cell.
SUPERWEAPON_ACTIVATED_FIELDS = ("cell_x", "cell_y")
MATCH_OUTCOME_FIELDS = ("house_id", "result", "campaign")
CAPTURE_FIELDS = ("old_house_id", "new_house_id", "type_id", "type_name",
                  "cell_x", "cell_y", "role", "tech_building")
INFILTRATE_FIELDS = ("owner_house_id", "infiltrator_house_id", "type_id",
                     "type_name", "cell_x", "cell_y", "role", "effect")
DETECTED_FIELDS = ("owner_house_id", "type_id", "type_name", "cell_x",
                   "cell_y", "sw_type", "sw_id", "list_index")
SOLD_FIELDS = ("type_id", "type_name", "cell_x", "cell_y")
PROMOTED_FIELDS = ("house_id", "type_id", "type_name", "cell_x", "cell_y",
                   "rank")


def _plain(value: Any, field: str) -> Any:
    """Struct stores numbers as doubles; identifiers should read as integers."""
    if field in INTEGER_FIELDS and isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _notify(port: Any, event: Mapping[str, Any], fields: tuple[str, ...],
            *, urgent: bool = False) -> None:
    data = event.get("data")
    data = data if isinstance(data, Mapping) else {}
    notice = {key: _plain(data[key], key) for key in fields if key in data}
    perception = event_perception(str(event["event"]), data)
    port.notify_agent(
        notice=event["event"], data=notice, urgent=urgent,
        frame=event.get("frame"),
        perception=[dict(item) for item in perception] or None)


def on_building_ready(port: Any, event: Mapping[str, Any]) -> None:
    """Tell the model which building now waits for placement."""
    _notify(port, event, NOTICE_FIELDS)


def on_unit_lost(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, UNIT_LOST_FIELDS)


def on_player_defeated(port: Any, event: Mapping[str, Any]) -> None:
    data = event.get("data")
    urgent = isinstance(data, Mapping) and data.get("is_local") is True
    _notify(port, event, PLAYER_DEFEATED_FIELDS, urgent=urgent)


def on_match_lifecycle(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, MATCH_FIELDS, urgent=event["event"] == "match_ended")


def on_unit_ready(port: Any, event: Mapping[str, Any]) -> None:
    """Tell the model a unit product finished; it is not on the map yet."""
    _notify(port, event, NOTICE_FIELDS)


def on_low_power(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, POWER_FIELDS)



def on_building_under_attack(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, ATTACK_FIELDS)


def on_harvester_under_attack(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, HARVESTER_FIELDS)


def on_building_destroyed(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, DESTROYED_FIELDS)


def on_superweapon_ready(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, SUPERWEAPON_FIELDS)


def on_superweapon_launched(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, SUPERWEAPON_FIELDS)


def on_superweapon_activated(port: Any, event: Mapping[str, Any]) -> None:
    """Forward the radar event that names where a superweapon took effect."""
    data = event.get("data")
    data = data if isinstance(data, Mapping) else {}
    if _plain(data.get("type"), "type") != 13:
        return
    port.notify_agent(
        notice="superweapon_activated",
        data={key: _plain(data[key], key)
              for key in SUPERWEAPON_ACTIVATED_FIELDS if key in data},
        frame=event.get("frame"))


def on_match_outcome(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, MATCH_OUTCOME_FIELDS)


def on_insufficient_funds(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, INSUFFICIENT_FUNDS_FIELDS)


def on_building_captured(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, CAPTURE_FIELDS)


def on_building_infiltrated(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, INFILTRATE_FIELDS)


def on_superweapon_detected(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, DETECTED_FIELDS)


def on_building_sold(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, SOLD_FIELDS)


def on_unit_promoted(port: Any, event: Mapping[str, Any]) -> None:
    _notify(port, event, PROMOTED_FIELDS)



ACTION = Action(
    name="building_ready",
    description="Notify the model when one of its buildings is ready to place.",
    events=(BUILDING_READY,),
    on_event=on_building_ready,
)

ACTIONS = (
    ACTION,
    Action(
        name="unit_lost",
        description="Notify the model when a unit is lost.",
        events=("unit_lost",),
        on_event=on_unit_lost,
    ),
    Action(
        name="player_defeated",
        description="Notify the model when a player is defeated; urgent for the local player.",
        events=("player_defeated",),
        on_event=on_player_defeated,
    ),
    Action(
        name="match_lifecycle",
        description="Notify the model when a match loads, starts or ends; urgent on ending.",
        events=("match_loading", "match_started", "match_ended"),
        on_event=on_match_lifecycle,
    ),
    Action(
        name="unit_ready",
        description="Notify the model when a unit finishes production in its factory.",
        events=(UNIT_READY,),
        on_event=on_unit_ready,
    ),
    Action(
        name="low_power",
        description="Notify the model when the native low-power EVA condition fires.",
        events=("low_power",),
        on_event=on_low_power,
    ),
    Action(
        name="building_under_attack",
        description="Notify the model when one of its buildings is attacked.",
        events=("building_under_attack",),
        on_event=on_building_under_attack,
    ),
    Action(
        name="harvester_under_attack",
        description="Notify the model when one of its harvesters is attacked.",
        events=("harvester_under_attack",),
        on_event=on_harvester_under_attack,
    ),
    Action(
        name="building_destroyed",
        description="Notify the model when one of its buildings is destroyed.",
        events=("building_destroyed",),
        on_event=on_building_destroyed,
    ),
    Action(
        name="superweapon_ready",
        description="Notify the model when one of its superweapons or skills is ready.",
        events=("superweapon_ready",),
        on_event=on_superweapon_ready,
    ),
    Action(
        name="superweapon_launched",
        description="Notify the model when any player fires a superweapon; the target is not known yet.",
        events=("superweapon_launched",),
        on_event=on_superweapon_launched,
    ),
    Action(
        name="match_outcome",
        description="Notify the model when a win/loss is decided, before scene exit.",
        events=("match_outcome",),
        on_event=on_match_outcome,
    ),
    Action(
        name="insufficient_funds",
        description="Notify the model when the native insufficient-funds EVA condition fires.",
        events=("insufficient_funds",),
        on_event=on_insufficient_funds,
    ),
    Action(
        name="building_captured",
        description="Notify the model when a building changes owner via engineer capture.",
        events=("building_captured",),
        on_event=on_building_captured,
    ),
    Action(
        name="building_infiltrated",
        description="Notify the model when an infiltration succeeds; effect may still be unknown.",
        events=("building_infiltrated",),
        on_event=on_building_infiltrated,
    ),
    Action(
        name="superweapon_detected",
        description="Notify the model when an enemy superweapon building is detected.",
        events=("superweapon_detected",),
        on_event=on_superweapon_detected,
    ),
    Action(
        name="building_sold",
        description="Notify the model when one of its buildings is sold.",
        events=("building_sold",),
        on_event=on_building_sold,
    ),
    Action(
        name="unit_promoted",
        description="Notify the model when one of its units gains a rank.",
        events=("unit_promoted",),
        on_event=on_unit_promoted,
    ),
    Action(
        name="superweapon_activated",
        description="Notify the model when a superweapon effect lands, with the target cell.",
        events=("radar_event",),
        on_event=on_superweapon_activated,
    ),
)
