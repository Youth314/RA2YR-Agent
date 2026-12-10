"""Fixed-capacity observation dictionaries with opaque, non-recycled IDs."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
import heapq
import secrets
from typing import Any

from .observations import QueryValidationError
from .type_lookup import (TYPE_ID, TYPE_NAME, TYPE_NAME_ZH,
                          select_type_indices)


UNIT_FIELDS = frozenset({
    "id", "type_id", "type_name", "type_name_zh", "owner_house_id", "is_mine",
    "health", "position", "mission", "veterancy", "passengers",
    "passenger_types", "inside_transport", "weapon", "target", "visible",
    "observed_frame", "deployed", "deploying",
})
BUILDING_FIELDS = ((UNIT_FIELDS - {"mission", "veterancy", "passengers", "passenger_types",
                                   "inside_transport", "target", "weapon", "type_name_zh",
                                   "deployed", "deploying"})
                   | {"garrison", "being_repaired", "is_primary_factory",
                      "can_be_primary_factory", "rally_point"})
#: Always returned when the caller names fields, so a row can be referenced later.
IDENTITY_FIELDS = ("id", "visible", "observed_frame")
#: Returned when the caller passes no field list: what an agent needs most often.
DEFAULT_UNIT_FIELDS = ("id", "type_id", "type_name", "type_name_zh", "is_mine",
                       "health", "position")
DEFAULT_BUILDING_FIELDS = ("id", "type_id", "type_name", "is_mine", "health",
                           "position", "garrison")
#: `fields=["*"]` asks for every field of the kind.
ALL_FIELDS = "*"


def normalize_owner(owner: int | str | None) -> int | str | None:
    """Accept a decimal string because some tool layers stringify numbers."""
    if isinstance(owner, str) and owner != "self" and owner.isdecimal():
        return int(owner)
    return owner


def validate_query(
    id: int | None, type_name: str | None, owner: int | str | None,
    visible: bool | None, fields: Sequence[str] | None, *, kind: str = "units",
) -> tuple[str, ...] | None:
    owner = normalize_owner(owner)
    if id is not None and (isinstance(id, bool) or not isinstance(id, int) or id < 0):
        raise QueryValidationError("id must be a nonnegative integer or null")
    if type_name is not None and (not isinstance(type_name, str) or not type_name.strip()):
        raise QueryValidationError("type_name must be a nonempty English name or null")
    if owner is not None and owner != "self" and (
        isinstance(owner, bool) or not isinstance(owner, int) or owner < 0
    ):
        raise QueryValidationError("owner must be 'self', a nonnegative House ID, or null")
    if visible is not None and not isinstance(visible, bool):
        raise QueryValidationError("visible must be true, false, or null")
    default = DEFAULT_BUILDING_FIELDS if kind == "buildings" else DEFAULT_UNIT_FIELDS
    if fields is None:
        return default
    if not isinstance(fields, Sequence) or isinstance(fields, (str, bytes)):
        raise QueryValidationError("fields must be a sequence of top-level field names or null")
    if list(fields) == [ALL_FIELDS]:
        return None
    allowed = BUILDING_FIELDS if kind == "buildings" else UNIT_FIELDS
    if any(not isinstance(field, str) or field not in allowed for field in fields):
        raise QueryValidationError(f"fields contains an unsupported {kind} field")
    if len(set(fields)) != len(fields):
        raise QueryValidationError("fields must not contain duplicates")
    return tuple(dict.fromkeys((*IDENTITY_FIELDS, *fields)))


class ObjectPool:
    """Store only previously visible public data; liveness stays internal.

    Retired slots are cleared immediately. Only objects explicitly preserved
    (transport/off-map) remain as unobserved entries for group recovery.
    """

    def __init__(self, capacity: int = 65536) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise ValueError("capacity must be a positive integer")
        self.capacity = capacity
        self._generation = 0
        self.reset()

    def reset(self) -> None:
        self._generation += 1
        self._slots: list[dict[str, Any] | None] = [None] * self.capacity
        self._free = list(range(self.capacity))
        self._by_address: dict[int, int] = {}
        self._by_id: dict[int, int] = {}
        self._by_unique: dict[int, int] = {}
        self._public_by_unique: dict[int, int] = {}
        self.frame: int | None = None
        self.player_id: int | None = None

    def update(
        self, live_addresses: set[int], observed: list[tuple[int, str, dict[str, Any]]],
        *, frame: int, player_id: int,
        preserve_addresses: set[int] | None = None,
    ) -> None:
        addresses = [address for address, _, _ in observed]
        if any(not address for address in addresses) or len(set(addresses)) != len(addresses):
            raise QueryValidationError("observation contains missing or duplicate object addresses")
        if not set(addresses) <= live_addresses:
            raise QueryValidationError("visible objects must belong to the full object snapshot")
        new_count = len(set(addresses) - self._by_address.keys())
        # An id is only valid while the object is currently visible. A live but
        # unobserved object (fog, transport, off-map) retires its public id;
        # if it reappears, it gets a new opaque id.
        preserve = set(preserve_addresses or ())
        retired = set(self._by_address) - set(addresses) - preserve
        if new_count > len(self._free) + len(retired):
            raise QueryValidationError("object pool capacity exhausted")
        # Copy before committing, so a bad payload cannot partially update the pool.
        rows = []
        for address, kind, row in observed:
            row = deepcopy(row)
            unique_id = int(row.pop("unique_id", 0) or address)
            rows.append((address, kind, row, unique_id))
        current_unique = {unique_id for _, _, _, unique_id in rows}
        for address in retired:
            slot = self._by_address.pop(address)
            old = self._slots[slot]
            # The same engine identity may move to another address (transport,
            # deployment, scenario snapshot churn); keep its public id.
            if old.get("unique_id") in current_unique:
                continue
            self._by_id.pop(old["data"]["id"], None)
            self._by_unique.pop(old.get("unique_id"), None)
            self._public_by_unique.pop(old.get("unique_id"), None)
            self._slots[slot] = None
            heapq.heappush(self._free, slot)
        for slot in self._by_id.values():
            record = self._slots[slot]
            if record is not None and record["data"].get("visible"):
                record["data"]["visible"] = False
        for address, kind, row, unique_id in rows:
            slot = self._by_unique.get(unique_id)
            if slot is not None and self._slots[slot]["alive"]:
                old_address = self._slots[slot].get("address")
                if old_address != address:
                    self._by_address.pop(old_address, None)
            else:
                slot = self._by_address.get(address)
            if slot is not None:
                old = self._slots[slot]
                old_row = old["data"]
                # Same UniqueID is the same engine object; only a different
                # identity at the same address indicates reuse.
                old_sig = old.get("unique_id")
                new_sig = unique_id
                if old_sig != new_sig:
                    # The address was reused by a different object between
                    # observations. Retire the old public id instead of
                    # silently rebinding it to the new object.
                    self._by_id.pop(old_row["id"], None)
                    self._by_unique.pop(old.get("unique_id"), None)
                    self._public_by_unique.pop(old.get("unique_id"), None)
                    self._by_address.pop(address, None)
                    self._slots[slot] = None
                    heapq.heappush(self._free, slot)
                    slot = None
            if slot is None:
                slot = heapq.heappop(self._free)
                old = self._slots[slot]
                if old is not None:
                    del self._by_id[old["data"]["id"]]
                record_id = self._public_by_unique.get(unique_id)
                if record_id is None or record_id not in self._by_id:
                    record_id = self._new_public_id()
                    self._public_by_unique[unique_id] = record_id
                self._by_address[address] = slot
                self._by_id[record_id] = slot
                self._by_unique[unique_id] = slot
            else:
                record_id = self._slots[slot]["data"]["id"]
            row.update(id=record_id, visible=True, observed_frame=frame)
            self._slots[slot] = {"address": address, "unique_id": unique_id,
                                 "alive": True, "kind": kind, "data": row}
            self._by_address[address] = slot
            self._by_unique[unique_id] = slot
        self.frame = frame
        self.player_id = player_id

    def apply_diff(self, rows: list[tuple[str, dict[str, Any]]],
                   removed: list[int], *, full: bool,
                   frame: int, player_id: int,
                   preserve_unique_ids: set[int] | None = None) -> None:
        """Apply an engine-side visible-object diff to the public pool."""
        current: set[int] = set()
        prepared = []
        for kind, row in rows:
            row = deepcopy(row)
            unique_id = int(row.pop("unique_id", 0) or 0)
            if unique_id in (0, 0xFFFFFFFF):
                continue
            if unique_id in current:
                continue
            current.add(unique_id)
            prepared.append((kind, row, unique_id))

        preserve = set(preserve_unique_ids or ())
        if full:
            for unique_id, slot in list(self._by_unique.items()):
                if unique_id not in current and unique_id not in preserve:
                    self._retire_slot(slot, unique_id)

        for unique_id in removed:
            if unique_id in preserve:
                slot = self._by_unique.get(unique_id)
                if slot is not None:
                    self._slots[slot]["data"]["visible"] = False
                continue
            slot = self._by_unique.get(unique_id)
            if slot is not None:
                self._retire_slot(slot, unique_id)

        for kind, row, unique_id in prepared:
            slot = self._by_unique.get(unique_id)
            if slot is None or not self._slots[slot]["alive"]:
                slot = self._allocate_slot(unique_id)
            record = self._slots[slot]
            public_id = record["data"]["id"]
            row.update(id=public_id, visible=True, observed_frame=frame)
            record["kind"] = kind
            record["data"] = row
            record["alive"] = True
        self.frame = frame
        self.player_id = player_id

    def _retire_slot(self, slot: int, unique_id: int) -> None:
        record = self._slots[slot]
        self._by_id.pop(record["data"]["id"], None)
        self._by_unique.pop(unique_id, None)
        self._public_by_unique.pop(unique_id, None)
        self._by_address.pop(record.get("address"), None)
        self._slots[slot] = None
        heapq.heappush(self._free, slot)

    def _allocate_slot(self, unique_id: int) -> int:
        slot = heapq.heappop(self._free)
        old = self._slots[slot]
        if old is not None:
            self._by_id.pop(old["data"]["id"], None)
            self._by_unique.pop(old.get("unique_id"), None)
            self._public_by_unique.pop(old.get("unique_id"), None)
        public_id = self._public_by_unique.get(unique_id)
        if public_id is None or public_id in self._by_id:
            public_id = self._new_public_id()
            self._public_by_unique[unique_id] = public_id
        self._by_id[public_id] = slot
        self._by_unique[unique_id] = slot
        self._slots[slot] = {"address": 0, "unique_id": unique_id,
                             "alive": True, "kind": "units",
                             "data": {"id": public_id, "visible": True}}
        return slot

    def _new_public_id(self) -> int:
        while True:
            value = secrets.randbits(63)
            if value and value not in self._by_id:
                return value

    @property
    def generation(self) -> int:
        """Identity-cache generation; changes when the pool is replaced."""
        return self._generation

    def resolve_unique_id(self, id: int, *, kind: str | None = None,
                          owned: bool = False) -> int:
        """Resolve a live public id to the engine's stable UniqueID."""
        slot = self._by_id.get(id)
        if slot is None:
            raise QueryValidationError(f"unknown or expired object id: {id}")
        record = self._slots[slot]
        row = record["data"]
        # The public id remains available for history, but a command must be
        # planned while the object is currently observed. A call that races the
        # shroud transition may still pass; after the next refresh it cannot.
        if not record["alive"] or not row["visible"]:
            raise QueryValidationError(
                f"object {id} is not currently observed on the map")
        if kind is not None and record["kind"] != kind:
            raise QueryValidationError(f"object {id} is not a {kind} object")
        if owned and (self.player_id is None or row["owner_house_id"] != self.player_id):
            raise QueryValidationError(f"object {id} is not owned by the current player")
        unique_id = int(record.get("unique_id", 0) or 0)
        if unique_id in (0, 0xFFFFFFFF):
            raise QueryValidationError(f"object {id} has no stable engine identity")
        return unique_id

    def resolve_address(self, id: int, *, kind: str | None = None,
                        owned: bool = False) -> int:
        """Resolve a live, currently observed public ID for an internal command."""
        if isinstance(id, bool) or not isinstance(id, int) or id < 0:
            raise QueryValidationError("object id must be a nonnegative integer")
        slot = self._by_id.get(id)
        if slot is None:
            raise QueryValidationError(f"unknown or expired object id: {id}")
        record = self._slots[slot]
        row = record["data"]
        if not record["alive"] or not row["visible"]:
            raise QueryValidationError(f"object {id} is not currently observed on the map")
        if kind is not None and record["kind"] != kind:
            raise QueryValidationError(f"object {id} is not a {kind} object")
        if owned and (self.player_id is None or row["owner_house_id"] != self.player_id):
            raise QueryValidationError(f"object {id} is not owned by the current player")
        return record["address"]

    def state(self, id: int) -> str:
        """Report whether an ID is observable now, merely retained, or gone.

        A retained ID keeps its number while the object is off the map, for
        example while it rides in a transport, so callers must not treat it as
        dead merely because it is not currently observed.
        """
        slot = self._by_id.get(id)
        if slot is None:
            return "gone"
        record = self._slots[slot]
        if not record["alive"]:
            return "gone"
        return "active" if record["data"]["visible"] else "unobserved"

    def kind_of(self, id: int) -> str | None:
        """Report the recorded kind of a live ID, or None when it was retired."""
        slot = self._by_id.get(id)
        if slot is None:
            return None
        record = self._slots[slot]
        return record["kind"] if record["alive"] else None

    def owner_of(self, id: int) -> int | None:
        """Report the recorded owner House of a live ID, or None when retired."""
        slot = self._by_id.get(id)
        if slot is None:
            return None
        record = self._slots[slot]
        if not record["alive"]:
            return None
        return record["data"]["owner_house_id"]

    def rows(self, kind: str, *, visible: bool | None = True) -> list[dict[str, Any]]:
        return [deepcopy(record["data"]) for slot in self._by_id.values()
                if (record := self._slots[slot])["kind"] == kind
                and (visible is None or record["data"]["visible"] == visible)]

    def _resolve_target(self, target: Any) -> Any:
        """Turn the engine's target pointer into a pooled ID when it is observed.

        A target that is not currently observed keeps its kind but no ID: saying
        which unseen object a unit is attacking would leak hidden information.
        """
        if not isinstance(target, dict) or target.get("kind") != "object":
            return target
        pointer = target.get("pointer") or 0
        slot = self._by_address.get(pointer)
        if slot is None:
            return {"kind": "object", "id": None, "resolved": False}
        record = self._slots[slot]
        if not record["alive"] or not record["data"]["visible"]:
            return {"kind": "object", "id": None, "resolved": False}
        return {"kind": "object", "id": record["data"]["id"],
                "type_name": record["data"]["type_name"], "resolved": True}

    def query_units(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        return self._query("units", id, type_name, owner, visible, fields)

    def query_buildings(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        return self._query("buildings", id, type_name, owner, visible, fields)

    def _query(self, kind: str, id: int | None, type_name: str | None,
               owner: int | str | None, visible: bool | None,
               fields: Sequence[str] | None) -> dict[str, Any]:
        owner = normalize_owner(owner)
        selected = validate_query(id, type_name, owner, visible, fields, kind=kind)
        if owner == "self":
            owner = self.player_id
        if id is not None and id in self._by_id:
            found = self._slots[self._by_id[id]]["kind"]
            if found != kind:
                other = "buildings" if kind == "units" else "units"
                raise ValueError(
                    f"id {id} belongs to {other}; query it with query_{other} instead")
        slots = self._by_id.values() if id is None else (() if id not in self._by_id else (self._by_id[id],))
        candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for slot in slots:
            record = self._slots[slot]
            row = record["data"]
            if record["kind"] != kind:
                continue
            if visible is not None and row["visible"] != visible:
                continue
            if owner is not None and row["owner_house_id"] != owner:
                continue
            candidates.append((record, row))
        if type_name is not None:
            type_fields = ((TYPE_ID, TYPE_NAME, TYPE_NAME_ZH)
                           if kind == "units" else (TYPE_ID, TYPE_NAME))
            rows = [row for _record, row in candidates]
            keep = set(select_type_indices(rows, type_name, fields=type_fields))
            candidates = [item for index, item in enumerate(candidates)
                          if index in keep]
        matches = []
        for _record, row in candidates:
            data = deepcopy(row if selected is None else {field: row[field] for field in selected})
            if kind == "units" and "target" in data:
                data["target"] = self._resolve_target(data["target"])
            matches.append(data)
        return {"frame": self.frame, "current_player_house_id": self.player_id,
                kind: matches, "returned": len(matches)}
