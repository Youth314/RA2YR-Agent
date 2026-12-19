"""Terrain-neutral map scenes shared by static and live adapters."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


#: Capability names a scene may advertise to styles and callers.
CAP_CELLS = "cells"
CAP_OBJECTS = "objects"
CAP_MARKERS = "markers"
CAP_PREVIEW = "preview"


@dataclass(frozen=True)
class MapCell:
    """One ground cell. Engine cell coordinates use the top-left corner."""

    x: int
    y: int
    land_type: str | None = None
    shrouded: bool = False
    visible: bool = True
    #: Adapter fields used by declarative filter rules, not by the default style.
    fields: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.fields, Mapping):
            raise ValueError("cell fields must be a mapping")
        object.__setattr__(self, "fields", dict(self.fields))


@dataclass(frozen=True)
class MapObject:
    """One currently visible unit or building and the cells it occupies."""

    id: int | None
    kind: str
    x: int
    y: int
    cells: tuple[tuple[int, int], ...] = ()
    type_name: str | None = None
    owner_house_id: int | None = None
    is_mine: bool = False
    visible: bool = True
    #: The object's center cell and its complete footprint when the adapter knows it.
    center: tuple[int, int] | None = None
    full_cells: tuple[tuple[int, int], ...] = ()
    #: Adapter fields used by declarative filter rules, not by the default style.
    fields: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.fields, Mapping):
            raise ValueError("object fields must be a mapping")
        object.__setattr__(self, "fields", dict(self.fields))
        if self.center is not None:
            cell = tuple(self.center)
            if len(cell) != 2 or any(
                    isinstance(value, bool) or not isinstance(value, int)
                    for value in cell):
                raise ValueError("object center must be a pair of cell integers")
            object.__setattr__(self, "center", cell)
        cells = tuple(self.full_cells)
        for cell in cells:
            if len(cell) != 2 or any(
                    isinstance(value, bool) or not isinstance(value, int)
                    for value in cell):
                raise ValueError("object footprint cells must be cell pairs")
        object.__setattr__(self, "full_cells", cells)


@dataclass(frozen=True)
class MapMarker:
    """A named map point that carries no game semantics by itself."""

    x: int
    y: int
    kind: str
    label: str | None = None


@dataclass(frozen=True)
class MapScene:
    """Semantic map data independent of any renderer or style."""

    width: int
    height: int
    capabilities: frozenset[str] = field(default_factory=frozenset)
    cells: tuple[MapCell, ...] = ()
    objects: tuple[MapObject, ...] = ()
    markers: tuple[MapMarker, ...] = ()
    source: str = "unknown"
    frame: int | None = None
    map_sha256: str | None = None
    #: Optional adapter-specific metadata that a style may use.
    metadata: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (isinstance(self.width, bool) or not isinstance(self.width, int)
                or self.width < 0):
            raise ValueError("scene width must be a nonnegative integer")
        if (isinstance(self.height, bool) or not isinstance(self.height, int)
                or self.height < 0):
            raise ValueError("scene height must be a nonnegative integer")
        if (isinstance(self.frame, bool) or
                (self.frame is not None and
                 (not isinstance(self.frame, int) or self.frame < 0))):
            raise ValueError("scene frame must be a nonnegative integer or null")
