"""Event-driven Actions: they turn game facts into model-facing notices.

These Actions are not tools. They declare which game events they care about and
decide what the model should be told, so notification policy lives next to the
event it concerns instead of inside the transport.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import Action

#: Game event published when the local player's building finishes and waits for
#: placement. The engine emits one record per completed building.
BUILDING_READY = "building_ready_to_place"

#: Fields worth showing the model; anything else stays in the log only.
NOTICE_FIELDS = ("type_id", "type_name", "line", "house_id")
#: Fields that are identifiers rather than measurements.
INTEGER_FIELDS = ("house_id", "match_id")
UNIT_LOST_FIELDS = ("house_id", "type_id", "type_name", "kind")
PLAYER_DEFEATED_FIELDS = ("house_id", "is_local")
MATCH_FIELDS = ("match_id", "stage", "house_id", "result")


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
    port.notify_agent(notice=event["event"], data=notice, urgent=urgent,
                      frame=event.get("frame"))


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
)
