"""Declarative field filters and custom paint layers for MapScene values."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .model import MapCell, MapMarker, MapObject, MapScene
from .paint import PaintItem, PaintPlan, color_json, parse_color


MAX_RULES = 64
DEFAULT_RULE_LAYER = 10
_MISSING = object()

_OPERATORS = frozenset({
    "eq", "ne", "lt", "lte", "gt", "gte", "in", "not_in", "contains",
    "startswith", "endswith", "exists",
})
_SOURCE_ALIASES = {
    "cells": "cells", "cell": "cells",
    "objects": "objects", "object": "objects",
    "buildings": "buildings", "building": "buildings",
    "units": "units", "unit": "units",
    "markers": "markers", "marker": "markers",
    "terrain": "terrain", "terrain_objects": "terrain",
    "infantry": "infantry", "aircraft": "aircraft",
}
_OBJECT_SOURCES = frozenset({"objects", "buildings", "units", "terrain",
                             "infantry", "aircraft"})
_FOOTPRINTS = frozenset({"visible", "all", "center"})


@dataclass(frozen=True)
class _FieldCondition:
    path: str
    checks: tuple[tuple[str, Any], ...]

    def matches(self, record: Mapping[str, Any]) -> bool:
        value = _lookup(record, self.path)
        for operator, expected in self.checks:
            if operator == "exists":
                if (value is not _MISSING) is not bool(expected):
                    return False
                continue
            if value is _MISSING:
                return False
            if not _compare(operator, value, expected):
                return False
        return True


@dataclass(frozen=True)
class _AllCondition:
    children: tuple[Any, ...]

    def matches(self, record: Mapping[str, Any]) -> bool:
        return all(child.matches(record) for child in self.children)


@dataclass(frozen=True)
class _AnyCondition:
    children: tuple[Any, ...]

    def matches(self, record: Mapping[str, Any]) -> bool:
        return any(child.matches(record) for child in self.children)


@dataclass(frozen=True)
class _NotCondition:
    child: Any

    def matches(self, record: Mapping[str, Any]) -> bool:
        return not self.child.matches(record)


@dataclass(frozen=True)
class Rule:
    source: str
    where: Any
    color: Any
    layer: int
    name: str
    footprint: str = "visible"


def _lookup(record: Mapping[str, Any], path: str) -> Any:
    value: Any = record
    for part in path.split("."):
        if isinstance(value, Mapping):
            if part not in value:
                return _MISSING
            value = value[part]
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            try:
                index = int(part)
            except ValueError:
                return _MISSING
            if index < 0 or index >= len(value):
                return _MISSING
            value = value[index]
        else:
            return _MISSING
    return value


def _compare(operator: str, actual: Any, expected: Any) -> bool:
    try:
        if operator == "eq":
            return actual == expected
        if operator == "ne":
            return actual != expected
        if operator in ("lt", "lte", "gt", "gte"):
            if operator == "lt":
                return actual < expected
            if operator == "lte":
                return actual <= expected
            if operator == "gt":
                return actual > expected
            return actual >= expected
        if operator == "in":
            return actual in expected
        if operator == "not_in":
            return actual not in expected
        if operator == "contains":
            return expected in actual
        if operator == "startswith":
            return isinstance(actual, str) and isinstance(expected, str) \
                and actual.startswith(expected)
        if operator == "endswith":
            return isinstance(actual, str) and isinstance(expected, str) \
                and actual.endswith(expected)
    except TypeError:
        return False
    return False


def _compile_operators(path: str, value: Any) -> _FieldCondition:
    if isinstance(value, Mapping):
        keys = set(value)
        operators = keys & _OPERATORS
        if operators and operators != keys:
            raise ValueError(
                f"condition for {path!r} mixes operators and literal keys")
        if operators:
            checks = []
            for operator in sorted(operators):
                operand = value[operator]
                if operator in ("in", "not_in") and not isinstance(
                        operand, (list, tuple)):
                    raise ValueError(
                        f"condition operator {operator!r} for {path!r} needs a list")
                if operator == "exists" and not isinstance(operand, bool):
                    raise ValueError(
                        f"condition operator 'exists' for {path!r} needs a boolean")
                checks.append((operator, operand))
            return _FieldCondition(path, tuple(checks))
    return _FieldCondition(path, (("eq", value),))


def _compile_where(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        children = tuple(_compile_where(item) for item in value)
        if any(child is None for child in children):
            return None
        return _AllCondition(tuple(child for child in children
                                   if child is not None))
    if not isinstance(value, Mapping):
        raise ValueError("where must be a mapping or a list of mappings")
    if not value:
        return None
    children: list[Any] = []
    for key, operand in value.items():
        if not isinstance(key, str) or not key:
            raise ValueError("where keys must be nonempty field names")
        if key == "$all":
            if not isinstance(operand, (list, tuple)):
                raise ValueError("$all expects a list of conditions")
            compiled = tuple(_compile_where(item) for item in operand)
            if any(item is None for item in compiled):
                raise ValueError("$all contains an empty condition")
            children.append(_AllCondition(compiled))
        elif key == "$any":
            if not isinstance(operand, (list, tuple)):
                raise ValueError("$any expects a list of conditions")
            compiled = tuple(_compile_where(item) for item in operand)
            if any(item is None for item in compiled):
                raise ValueError("$any contains an empty condition")
            children.append(_AnyCondition(compiled))
        elif key == "$not":
            child = _compile_where(operand)
            if child is None:
                raise ValueError("$not expects a nonempty condition")
            children.append(_NotCondition(child))
        elif key.startswith("$"):
            raise ValueError(f"unknown condition group: {key!r}")
        else:
            children.append(_compile_operators(key, operand))
    if not children:
        return None
    if len(children) == 1:
        return children[0]
    return _AllCondition(tuple(children))


def _collect_cell_fields(condition: Any, names: set[str]) -> None:
    if condition is None:
        return
    if isinstance(condition, _FieldCondition):
        top = condition.path.split(".", 1)[0]
        if top not in ("x", "y"):
            names.add(top)
    elif isinstance(condition, (_AllCondition, _AnyCondition)):
        for child in condition.children:
            _collect_cell_fields(child, names)
    elif isinstance(condition, _NotCondition):
        _collect_cell_fields(condition.child, names)


def parse_rules(value: Any) -> tuple[Rule, ...]:
    """Validate and compile the public rule list."""
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError("rules must be a list of rule objects")
    if len(value) > MAX_RULES:
        raise ValueError(f"at most {MAX_RULES} rules are allowed")
    result: list[Rule] = []
    names: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ValueError(f"rule {index} must be an object")
        unknown = set(item) - {"source", "where", "color", "layer",
                               "name", "footprint"}
        if unknown:
            raise ValueError(f"rule {index} has unknown key(s): "
                             + ", ".join(sorted(map(str, unknown))))
        source = item.get("source")
        if not isinstance(source, str) or source.lower() not in _SOURCE_ALIASES:
            raise ValueError(f"rule {index} has an unknown source: {source!r}")
        canonical = _SOURCE_ALIASES[source.lower()]
        if "color" not in item:
            raise ValueError(f"rule {index} must define a color")
        try:
            color = parse_color(item["color"])
        except ValueError as error:
            raise ValueError(f"rule {index} color: {error}") from error
        layer = item.get("layer", DEFAULT_RULE_LAYER)
        if isinstance(layer, bool) or not isinstance(layer, int):
            raise ValueError(f"rule {index} layer must be an integer")
        name = item.get("name", f"rule-{index}")
        if not isinstance(name, str) or not name or len(name) > 80:
            raise ValueError(
                f"rule {index} name must be a nonempty string of at most 80 characters")
        if name in names:
            raise ValueError(f"duplicate rule name: {name!r}")
        names.add(name)
        footprint = item.get("footprint")
        if footprint is None:
            footprint = "visible"
        if not isinstance(footprint, str) or footprint.lower() not in _FOOTPRINTS:
            raise ValueError(
                f"rule {index} footprint must be one of: visible, all, center")
        footprint = footprint.lower()
        if canonical not in _OBJECT_SOURCES and footprint != "visible":
            raise ValueError(
                f"rule {index} footprint only applies to object sources")
        where = item.get("where")
        condition = _compile_where(where)
        result.append(Rule(source=canonical, where=condition, color=color,
                           layer=layer, name=name, footprint=footprint))
    return tuple(result)


def cell_fields_for_rules(rules: Sequence[Rule]) -> tuple[str, ...]:
    """Top-level snapshot cell fields needed by cell rules."""
    names: set[str] = set()
    for rule in rules:
        if rule.source == "cells":
            _collect_cell_fields(rule.where, names)
    return tuple(sorted(names))


def _cell_record(cell: MapCell) -> dict[str, Any]:
    record = dict(cell.fields)
    record.setdefault("x", cell.x)
    record.setdefault("y", cell.y)
    record.setdefault("shrouded", cell.shrouded)
    record.setdefault("visible", cell.visible)
    return record


def _object_record(obj: MapObject) -> dict[str, Any]:
    record = dict(obj.fields)
    record.setdefault("kind", obj.kind)
    record.setdefault("id", obj.id)
    record.setdefault("type_name", obj.type_name)
    record.setdefault("owner_house_id", obj.owner_house_id)
    record.setdefault("is_mine", obj.is_mine)
    record.setdefault("visible", obj.visible)
    record.setdefault("x", obj.x)
    record.setdefault("y", obj.y)
    if obj.center is not None:
        record.setdefault("center_x", obj.center[0])
        record.setdefault("center_y", obj.center[1])
    return record


def _marker_record(marker: MapMarker) -> dict[str, Any]:
    return {"x": marker.x, "y": marker.y, "kind": marker.kind,
            "label": marker.label}


def _matches_source(rule: Rule, obj: MapObject) -> bool:
    if rule.source == "objects":
        return True
    if rule.source == "buildings":
        return obj.kind == "building"
    if rule.source == "units":
        return obj.kind == "unit"
    if rule.source == "terrain":
        return obj.kind == "terrain"
    if rule.source in ("infantry", "aircraft"):
        section = obj.fields.get("section")
        return isinstance(section, str) and section.lower() == rule.source
    return False


def _run_items(cells: Sequence[tuple[int, int]], *, color: Any, layer: int
               ) -> list[PaintItem]:
    rows: dict[int, set[int]] = {}
    for x, y in cells:
        rows.setdefault(y, set()).add(x)
    items: list[PaintItem] = []
    for y in sorted(rows):
        xs = sorted(rows[y])
        start = last = xs[0]
        for x in xs[1:]:
            if x == last + 1:
                last = x
                continue
            items.append(PaintItem(x=start, y=y, color=color,
                                   width=last - start + 1, layer=layer))
            start = last = x
        items.append(PaintItem(x=start, y=y, color=color,
                               width=last - start + 1, layer=layer))
    return items


def _object_cells(obj: MapObject, footprint: str) -> tuple[tuple[int, int], ...]:
    if footprint == "center":
        return (obj.center,) if obj.center is not None else ((obj.x, obj.y),)
    if footprint == "all":
        return obj.full_cells or obj.cells or ((obj.x, obj.y),)
    return obj.cells or ((obj.x, obj.y),)


def rule_plan(scene: MapScene, rules: Sequence[Rule]) -> PaintPlan:
    """Evaluate rules against one scene and convert matches to rectangles."""
    items: list[PaintItem] = []
    legend: dict[str, dict[str, Any]] = {}
    for rule in rules:
        matched = False
        cells: list[tuple[int, int]] = []
        if rule.source == "cells":
            for cell in scene.cells:
                if rule.where is not None and not rule.where.matches(_cell_record(cell)):
                    continue
                cells.append((cell.x, cell.y))
                matched = True
        elif rule.source == "markers":
            for marker in scene.markers:
                if (rule.where is not None
                        and not rule.where.matches(_marker_record(marker))):
                    continue
                cells.append((marker.x, marker.y))
                matched = True
        else:
            for obj in scene.objects:
                if not _matches_source(rule, obj):
                    continue
                if (rule.where is not None
                        and not rule.where.matches(_object_record(obj))):
                    continue
                cells.extend(_object_cells(obj, rule.footprint))
                matched = True
        if not matched:
            continue
        items.extend(_run_items(cells, color=rule.color, layer=rule.layer))
        legend[rule.name] = {"color": color_json(rule.color), "layer": rule.layer}
    return PaintPlan(items=tuple(items), legend=legend)
