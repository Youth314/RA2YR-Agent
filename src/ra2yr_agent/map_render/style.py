"""The default semantic style: terrain, shroud and visible objects as cells."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .model import MapScene
from .paint import PaintItem, PaintPlan, color_json, parse_color


LAYER_TERRAIN = 0
LAYER_SHROUD = 1
LAYER_BUILDING = 2
LAYER_UNIT = 3
LAYER_MARKER = 4

LAYERS = ("terrain", "shroud", "buildings", "units", "markers")
DEFAULT_LAYERS = ("terrain", "shroud", "buildings", "units")

TERRAIN_COLORS = {
    "clear": "#5c8a5e",
    "road": "#888888",
    "water": "#2c62a6",
    "rock": "#775b42",
    "wall": "#444444",
    "tiberium": "#994ebe",
    "beach": "#ceb982",
    "rough": "#a08258",
    "ice": "#b1d6e6",
    "railroad": "#5a5a5a",
    "tunnel": "#262626",
    "weeds": "#6b7c40",
    "unknown": "#6e6e6e",
}
COLOR_DEFAULTS = {
    **TERRAIN_COLORS,
    "shrouded": "#0c0c10",
    "unit.self": "#00e5ff",
    "unit.other": "#ffbe00",
    "building.self": "#00be78",
    "building.other": "#dc3c3c",
    "marker": "#ffffff",
}


def _normalize_colors(colors: Mapping[str, Any] | None) -> dict[str, Any]:
    result = {key: parse_color(value) for key, value in COLOR_DEFAULTS.items()}
    if colors is None:
        return result
    if not isinstance(colors, Mapping):
        raise ValueError("colors must be a mapping of style keys to colors")
    unknown = sorted(set(colors) - set(COLOR_DEFAULTS))
    if unknown:
        raise ValueError("unknown map color key(s): " + ", ".join(unknown))
    for key, value in colors.items():
        result[key] = parse_color(value)
    return result


def _normalize_layers(layers: Sequence[str] | None) -> tuple[str, ...]:
    if layers is None:
        return DEFAULT_LAYERS
    if isinstance(layers, (str, bytes)):
        raise ValueError("layers must be a sequence of layer names")
    try:
        values = tuple(layers)
    except TypeError as error:
        raise ValueError("layers must be a sequence of layer names") from error
    unknown = sorted({value for value in values
                      if not isinstance(value, str) or value not in LAYERS})
    if unknown:
        raise ValueError("unknown map layer(s): " + ", ".join(str(value) for value in unknown))
    return values


def _cell_runs(cells, key_for):
    """Yield (x, y, width, key) horizontal runs of cells with the same key."""
    ordered = sorted(cells, key=lambda item: (item.y, item.x))
    run = None
    for cell in ordered:
        key = key_for(cell)
        if key is None:
            if run is not None:
                yield run
                run = None
            continue
        if (run is not None and run[1] == cell.y and run[3] == key
                and run[0] + run[2] == cell.x):
            run = (run[0], run[1], run[2] + 1, key)
            continue
        if run is not None:
            yield run
        run = (cell.x, cell.y, 1, key)
    if run is not None:
        yield run


def _object_runs(obj) -> list[tuple[int, int, int, str]]:
    cells = obj.cells or ((obj.x, obj.y),)
    ordered = sorted(set(cells), key=lambda item: (item[1], item[0]))
    key = ("building" if obj.kind == "building" else "unit") + (
        ".self" if obj.is_mine else ".other")
    runs = []
    current = None
    for x, y in ordered:
        if current is not None and current[1] == y and current[0] + current[2] == x:
            current = (current[0], current[1], current[2] + 1, key)
        else:
            if current is not None:
                runs.append(current)
            current = (x, y, 1, key)
    if current is not None:
        runs.append(current)
    return runs


class DefaultMapStyle:
    """Color terrain, shroud, visible objects and markers into cell rectangles."""

    def plan(self, scene: MapScene, *, layers: Sequence[str] | None = None,
             colors: Mapping[str, Any] | None = None) -> PaintPlan:
        if not isinstance(scene, MapScene):
            raise ValueError("style input must be a MapScene")
        selected = set(_normalize_layers(layers))
        palette = _normalize_colors(colors)
        items: list[PaintItem] = []
        used: dict[str, int] = {}

        def emit(x: int, y: int, width: int, key: str, layer: int) -> None:
            items.append(PaintItem(x=x, y=y, width=width, height=1,
                                   color=palette[key], layer=layer))
            used[key] = layer

        if "terrain" in selected:
            for x, y, width, key in _cell_runs(
                    scene.cells, lambda cell: None if cell.shrouded
                    else (str(cell.land_type).lower()
                          if cell.land_type is not None else "unknown")):
                emit(x, y, width, key if key in TERRAIN_COLORS else "unknown",
                     LAYER_TERRAIN)
        if "shroud" in selected:
            for x, y, width, _key in _cell_runs(
                    scene.cells, lambda cell: "shrouded" if cell.shrouded else None):
                emit(x, y, width, "shrouded", LAYER_SHROUD)
        if "buildings" in selected or "units" in selected:
            for obj in scene.objects:
                if not obj.visible:
                    continue
                if obj.kind == "building" and "buildings" not in selected:
                    continue
                if obj.kind == "unit" and "units" not in selected:
                    continue
                if obj.kind not in ("unit", "building"):
                    continue
                layer = LAYER_BUILDING if obj.kind == "building" else LAYER_UNIT
                for x, y, width, key in _object_runs(obj):
                    emit(x, y, width, key, layer)
        if "markers" in selected:
            for marker in scene.markers:
                emit(marker.x, marker.y, 1, "marker", LAYER_MARKER)

        legend = {
            key: {"color": color_json(palette[key]), "layer": layer}
            for key, layer in sorted(used.items(), key=lambda item: (item[1], item[0]))
        }
        return PaintPlan(items=tuple(items), legend=legend)


DEFAULT_STYLE = DefaultMapStyle()
