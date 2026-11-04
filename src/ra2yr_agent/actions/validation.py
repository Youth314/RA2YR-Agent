"""Argument checks derived from an Action's input schema.

The schema is the only description of a tool's input shape, so the server walks
it before dispatch instead of trusting a second, hand-written validator to stay
in step with it. Only the keywords this catalog uses are understood; meeting any
other one is reported as a schema defect rather than silently allowed.
"""

from __future__ import annotations

import inspect
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from .base import Action

#: Keywords that document a schema without constraining an argument.
_ANNOTATIONS = frozenset({"default", "description", "title"})

#: Keywords a schema in this catalog may use.
_SUPPORTED = frozenset({
    "type", "enum", "oneOf", "anyOf",
    "properties", "required", "additionalProperties",
    "items", "minItems", "maxItems", "uniqueItems",
    "minimum", "maximum", "minLength", "maxLength",
})

_TYPES: dict[str, Any] = {
    "object": lambda value: isinstance(value, Mapping),
    "array": lambda value: isinstance(value, (list, tuple)) and not isinstance(value, str),
    "string": lambda value: isinstance(value, str),
    # `bool` is an `int` in Python but a separate type in JSON.
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "null": lambda value: value is None,
}


def _label(path: str) -> str:
    return path or "arguments"


def _fail(path: str, message: str) -> None:
    raise ValueError(f"{_label(path)} {message}")


def _render(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _describe(value: Any) -> str:
    """The JSON type and rendered value, short enough for an error message."""
    if value is None:
        kind = "null"
    elif isinstance(value, bool):
        kind = "boolean"
    elif isinstance(value, (int, float)):
        kind = "number"
    elif isinstance(value, str):
        kind = "string"
    elif isinstance(value, Mapping):
        kind = "object"
    elif isinstance(value, (list, tuple)):
        kind = "array"
    else:
        kind = type(value).__name__
    rendered = _render(value)
    if len(rendered) > 80:
        rendered = rendered[:77] + "..."
    return f"got {kind} {rendered}"


def _same(left: Any, right: Any) -> bool:
    """JSON equality: booleans never equal numbers, and 1 never equals true."""
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, Mapping) or isinstance(right, Mapping):
        return (isinstance(left, Mapping) and isinstance(right, Mapping)
                and left.keys() == right.keys()
                and all(_same(left[key], right[key]) for key in left))
    if isinstance(left, (list, tuple)) or isinstance(right, (list, tuple)):
        return (isinstance(left, (list, tuple)) and isinstance(right, (list, tuple))
                and len(left) == len(right)
                and all(_same(a, b) for a, b in zip(left, right)))
    return left == right


def _matches(schema: Mapping[str, Any], value: Any, path: str) -> bool:
    """Whether a value satisfies a sub-schema, without raising."""
    try:
        _check(schema, value, path)
    except ValueError:
        return False
    return True


def _check_type(expected: Any, value: Any, path: str) -> None:
    names = expected if isinstance(expected, list) else [expected]
    for name in names:
        predicate = _TYPES.get(name)
        if predicate is None:
            raise ValueError(f"unsupported schema type {name!r} in {_label(path)}")
        if predicate(value):
            return
    _fail(path, f"must be of type {' or '.join(names)}; {_describe(value)}")


def _check_scalar(schema: Mapping[str, Any], value: Any, path: str) -> None:
    if isinstance(value, str):
        shortest = schema.get("minLength")
        longest = schema.get("maxLength")
        if shortest is not None and len(value) < shortest:
            _fail(path, f"must be at least {shortest} characters")
        if longest is not None and len(value) > longest:
            _fail(path, f"must be at most {longest} characters")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        floor = schema.get("minimum")
        ceiling = schema.get("maximum")
        if floor is not None and value < floor:
            _fail(path, f"must be at least {floor}")
        if ceiling is not None and value > ceiling:
            _fail(path, f"must be at most {ceiling}")


def _check_array(schema: Mapping[str, Any], value: Sequence[Any], path: str) -> None:
    shortest = schema.get("minItems")
    longest = schema.get("maxItems")
    if shortest is not None and len(value) < shortest:
        _fail(path, f"must hold at least {shortest} items")
    if longest is not None and len(value) > longest:
        _fail(path, f"must hold at most {longest} items")
    if schema.get("uniqueItems") is True:
        seen: list[Any] = []
        for item in value:
            if any(_same(item, other) for other in seen):
                _fail(path, "must not repeat items")
            seen.append(item)
    items = schema.get("items")
    if items is not None:
        for index, item in enumerate(value):
            _check(items, item, f"{path}[{index}]" if path else f"[{index}]")


def _check_object(schema: Mapping[str, Any], value: Mapping[str, Any], path: str) -> None:
    for key in schema.get("required", ()):
        if key not in value:
            _fail(path, f"must include {key}")
    properties = schema.get("properties", {})
    extra = sorted(set(value) - set(properties))
    if schema.get("additionalProperties") is False and extra:
        _fail(path, f"does not accept {', '.join(extra)}")
    for key, item in value.items():
        sub = properties.get(key)
        if sub is not None:
            _check(sub, item, f"{path}.{key}" if path else key)


def _check(schema: Mapping[str, Any], value: Any, path: str) -> None:
    unknown = set(schema) - _SUPPORTED - _ANNOTATIONS
    if unknown:
        raise ValueError(f"schema for {_label(path)} uses unsupported keyword(s): "
                         + ", ".join(sorted(unknown)))
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        _fail(path, "has unsupported value; must be one of "
              + ", ".join(_render(option) for option in schema["enum"]))
    if "type" in schema:
        _check_type(schema["type"], value, path)
    if "oneOf" in schema:
        matches = sum(1 for option in schema["oneOf"] if _matches(option, value, path))
        if matches != 1:
            _fail(path, f"must match exactly one of {len(schema['oneOf'])} allowed shapes; "
                  + _describe(value))
    if "anyOf" in schema:
        if not any(_matches(option, value, path) for option in schema["anyOf"]):
            _fail(path, f"must match one of {len(schema['anyOf'])} allowed shapes; "
                  + _describe(value))
    if isinstance(value, Mapping):
        _check_object(schema, value, path)
    elif isinstance(value, (list, tuple)) and not isinstance(value, str):
        _check_array(schema, value, path)
    elif any(key in schema for key in ("minimum", "maximum", "minLength", "maxLength")):
        _check_scalar(schema, value, path)


def _json_value(value: Any, path: str, ancestors: frozenset[int] = frozenset()) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        _fail(path, "must contain only finite JSON numbers")
    if isinstance(value, (Mapping, list, tuple)):
        if id(value) in ancestors:
            _fail(path, "must not contain cycles")
        ancestors = ancestors | {id(value)}
        if isinstance(value, Mapping):
            for key, item in value.items():
                if not isinstance(key, str):
                    _fail(path, "must have string object keys")
                _json_value(item, f"{path}.{key}", ancestors)
        else:
            for index, item in enumerate(value):
                _json_value(item, f"{path}[{index}]", ancestors)
    elif value is not None and not isinstance(value, (str, bool, int, float)):
        _fail(path, "must contain only JSON values")


def validate_schema(schema: Mapping[str, Any]) -> None:
    """Validate the entire supported schema subset, including unused branches.

    Boolean schemas, references, patterns, tuple items, schema-valued additional
    properties and all unlisted JSON Schema keywords are deliberately unsupported.
    """
    _json_value(schema, "schema")
    _validate_schema(schema, "schema")


def _validate_schema(schema: Any, path: str) -> None:
    if not isinstance(schema, Mapping):
        _fail(path, "must be a schema object")
    unknown = set(schema) - _SUPPORTED - _ANNOTATIONS
    if unknown:
        _fail(path, "uses unsupported keyword(s): " + ", ".join(sorted(unknown)))
    if "type" in schema:
        types = schema["type"]
        types = types if isinstance(types, list) else [types]
        if (not types or any(not isinstance(t, str) or t not in _TYPES for t in types)
                or len(types) != len(set(types))):
            _fail(path, "has invalid type")
    for key in ("description", "title"):
        if key in schema and not isinstance(schema[key], str):
            _fail(path, f"{key} must be a string")
    for key in ("oneOf", "anyOf"):
        if key in schema:
            options = schema[key]
            if not isinstance(options, list) or not options:
                _fail(path, f"{key} must be a nonempty array of schemas")
            for index, option in enumerate(options):
                _validate_schema(option, f"{path}.{key}[{index}]")
    if "enum" in schema:
        options = schema["enum"]
        if not isinstance(options, list) or not options:
            _fail(path, "enum must be a nonempty array")
        for index, option in enumerate(options):
            if any(_same(option, other) for other in options[:index]):
                _fail(path, "enum must not repeat values")
    if "properties" in schema:
        properties = schema["properties"]
        if not isinstance(properties, Mapping):
            _fail(path, "properties must be an object")
        for name, sub in properties.items():
            _validate_schema(sub, f"{path}.properties.{name}")
    if "required" in schema:
        required = schema["required"]
        if (not isinstance(required, list) or any(not isinstance(k, str) for k in required)
                or len(required) != len(set(required))):
            _fail(path, "required must be an array of unique strings")
    for key in ("additionalProperties", "uniqueItems"):
        if key in schema and not isinstance(schema[key], bool):
            _fail(path, f"{key} must be a boolean")
    if "items" in schema:
        _validate_schema(schema["items"], f"{path}.items")
    for key in ("minItems", "maxItems", "minLength", "maxLength"):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            _fail(path, f"{key} must be a nonnegative integer")
    for key in ("minimum", "maximum"):
        if key in schema and (isinstance(schema[key], bool)
                              or not isinstance(schema[key], (int, float))):
            _fail(path, f"{key} must be a finite number")
    for low, high in (("minimum", "maximum"), ("minItems", "maxItems"),
                      ("minLength", "maxLength")):
        if low in schema and high in schema and schema[low] > schema[high]:
            _fail(path, f"{low} must not exceed {high}")


def with_schema_validation(action: Action) -> Action:
    """Return an Action whose validate runs schema checks before custom checks."""
    if not action.exposes_tool:
        return action
    schema = action.input_schema
    validate_schema(schema)
    custom = action.validate

    def validate(arguments: Mapping[str, Any]) -> None:
        check_schema(schema, arguments)
        if custom is not None:
            result = custom(arguments)
            if inspect.isawaitable(result) or inspect.isasyncgen(result) or inspect.isgenerator(result):
                if inspect.iscoroutine(result) or inspect.isgenerator(result):
                    result.close()
                raise ValueError("Action validate must run synchronously, not return deferred work")

    return replace(action, validate=validate)


def check_schema(schema: Mapping[str, Any], arguments: Mapping[str, Any]) -> None:
    """Reject arguments the schema does not allow.

    @param schema - the Action's input schema.
    @param arguments - the call arguments exactly as the model sent them.
    @returns nothing; a rejected call raises.
    @raises ValueError - naming the first offending field.
    """
    validate_schema(schema)
    if not isinstance(arguments, Mapping):
        raise ValueError("arguments must be an object")
    _json_value(arguments, "arguments")
    _check(schema, arguments, "")
