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


def on_building_ready(port: Any, event: Mapping[str, Any]) -> None:
    """Tell the model which building now waits for placement."""
    data = event.get("data")
    fields = dict(data) if isinstance(data, Mapping) else {}
    notice = {key: fields[key] for key in NOTICE_FIELDS if key in fields}
    port.notify_agent(notice=BUILDING_READY, data=notice, urgent=False,
                      frame=event.get("frame"))


ACTION = Action(
    name="building_ready",
    description="Notify the model when one of its buildings is ready to place.",
    events=(BUILDING_READY,),
    on_event=on_building_ready,
)

ACTIONS = (ACTION,)
