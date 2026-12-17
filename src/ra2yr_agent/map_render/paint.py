"""Renderer-facing paint values; this module knows no terrain or game rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from .model import MapScene


Color = tuple[int, int, int] | tuple[int, int, int, int]
ColorLike = str | Sequence[int]

MIN_CELL_SIZE = 1
MAX_CELL_SIZE = 16
MAX_VIEW_SIDE = 2048
MAX_VIEW_PIXELS = 4_194_304
MAX_PAINT_ITEMS = 262_144
MAX_ITEM_COORDINATE = 1_048_576


def parse_color(value: Any) -> Color:
    """Normalize ``#RRGGBB``/``#RRGGBBAA`` or an RGB(A) sequence to integers."""
    if isinstance(value, str):
        text = value.strip()
        if not text.startswith("#"):
            raise ValueError("color strings must look like #RRGGBB or #RRGGBBAA")
        digits = text[1:]
        if len(digits) not in (6, 8):
            raise ValueError("color strings must look like #RRGGBB or #RRGGBBAA")
        try:
            values = tuple(int(digits[index:index + 2], 16)
                           for index in range(0, len(digits), 2))
        except ValueError as error:
            raise ValueError(f"invalid color: {value!r}") from error
        return values  # type: ignore[return-value]
    if isinstance(value, (list, tuple)):
        if len(value) not in (3, 4):
            raise ValueError("color sequences must contain three or four channels")
        values = tuple(value)
        if any(isinstance(channel, bool)
               or not isinstance(channel, int)
               or not 0 <= channel <= 255 for channel in values):
            raise ValueError("color channels must be integers from 0 to 255")
        return values  # type: ignore[return-value]
    raise ValueError("colors must be a string or a three/four channel sequence")


def color_json(value: Color) -> str:
    """Stable lower-case hex form used by metadata and legends."""
    channels = tuple(value) if len(value) == 4 else (*value, 255)
    if channels[3] == 255:
        return "#" + "".join(f"{channel:02x}" for channel in channels[:3])
    return "#" + "".join(f"{channel:02x}" for channel in channels)


@dataclass(frozen=True)
class PaintItem:
    """Fill one rectangle measured in whole map cells."""

    x: int
    y: int
    color: Any
    width: int = 1
    height: int = 1
    layer: int = 0

    def __post_init__(self) -> None:
        for name, value in (("x", self.x), ("y", self.y),
                            ("width", self.width), ("height", self.height)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"paint item {name} must be an integer")
        if self.x < 0 or self.y < 0:
            raise ValueError("paint item origin must be nonnegative")
        if self.width < 1 or self.height < 1:
            raise ValueError("paint item size must be positive")
        if self.x + self.width > MAX_ITEM_COORDINATE or \
                self.y + self.height > MAX_ITEM_COORDINATE:
            raise ValueError("paint item is outside the supported coordinate range")
        if isinstance(self.layer, bool) or not isinstance(self.layer, int):
            raise ValueError("paint item layer must be an integer")
        object.__setattr__(self, "color", parse_color(self.color))


@dataclass(frozen=True)
class View:
    """The cell rectangle and pixel scale rendered to the canvas."""

    x: int = 0
    y: int = 0
    width: int | None = None
    height: int | None = None
    cell_size: int = 4
    background: Any = (0, 0, 0, 255)

    def __post_init__(self) -> None:
        if isinstance(self.cell_size, bool) or not isinstance(self.cell_size, int) \
                or not MIN_CELL_SIZE <= self.cell_size <= MAX_CELL_SIZE:
            raise ValueError(
                f"cell_size must be an integer from {MIN_CELL_SIZE} to {MAX_CELL_SIZE}")
        for name, value in (("x", self.x), ("y", self.y)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"view {name} must be a nonnegative integer")
        if self.width is not None and (
                isinstance(self.width, bool) or not isinstance(self.width, int)
                or self.width < 1):
            raise ValueError("view width must be a positive integer or null")
        if self.height is not None and (
                isinstance(self.height, bool) or not isinstance(self.height, int)
                or self.height < 1):
            raise ValueError("view height must be a positive integer or null")
        if self.width is not None and self.width > MAX_ITEM_COORDINATE:
            raise ValueError("view width is outside the supported coordinate range")
        if self.height is not None and self.height > MAX_ITEM_COORDINATE:
            raise ValueError("view height is outside the supported coordinate range")
        object.__setattr__(self, "background", parse_color(self.background))

    @property
    def bounds(self) -> tuple[int, int, int, int] | None:
        if self.width is None or self.height is None:
            return None
        return self.x, self.y, self.width, self.height


@dataclass(frozen=True)
class PaintPlan:
    """What a style asks the renderer to fill, plus its color legend."""

    items: tuple[PaintItem, ...] = ()
    legend: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        items = tuple(self.items)
        if any(not isinstance(item, PaintItem) for item in items):
            raise ValueError("paint plans may contain only PaintItem values")
        object.__setattr__(self, "items", items)
        if not isinstance(self.legend, Mapping):
            raise ValueError("paint plan legend must be a mapping")
        object.__setattr__(self, "legend", {key: dict(value)
                                            for key, value in self.legend.items()})


@dataclass(frozen=True)
class RenderResult:
    """Encoded image plus the coordinate and color facts needed to read it."""

    png: bytes
    bounds: tuple[int, int, int, int]
    pixel_width: int
    pixel_height: int
    cell_size: int
    frame: int | None
    map_sha256: str | None
    legend: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


class MapStyle(Protocol):
    """Maps semantic scene data to renderer paint items and color metadata."""

    def plan(self, scene: MapScene, *, layers: Sequence[str] | None = None,
             colors: Mapping[str, Any] | None = None) -> PaintPlan:
        ...
