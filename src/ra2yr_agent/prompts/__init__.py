"""Model-facing text loaded from package resources, independently of the cwd."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from copy import deepcopy
from functools import cache
from importlib.resources import files
from typing import Any


class PromptResourceError(ValueError):
    """A required prompt resource is missing, malformed or inconsistent."""


def _read_text(resource: Any) -> str:
    try:
        return resource.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise PromptResourceError(f"cannot read prompt resource {resource}: {exc}") from exc


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise PromptResourceError(f"duplicate prompt key: {name}")
        result[name] = value
    return result


@cache
def mcp_instructions() -> str:
    """Return the instruction body, excluding the Markdown file's final newline."""
    text = _read_text(files(__package__).joinpath("mcp-instructions.md")).removesuffix("\n")
    if not text.strip():
        raise PromptResourceError("MCP instructions must not be blank")
    return text


def _validate_text(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PromptResourceError(f"{context} must be a nonblank string")


@cache
def _tool_prompts() -> dict[str, dict[str, Any]]:
    root = files(__package__).joinpath("tools")
    try:
        resources = sorted(
            (item for item in root.iterdir() if item.name.endswith(".json")),
            key=lambda item: item.name,
        )
    except OSError as exc:
        raise PromptResourceError(f"cannot list tool prompt resources: {exc}") from exc
    if not resources:
        raise PromptResourceError("no tool prompt resources found")
    prompts: dict[str, dict[str, Any]] = {}
    for resource in resources:
        try:
            data = json.loads(_read_text(resource), object_pairs_hook=_unique_object)
        except json.JSONDecodeError as exc:
            raise PromptResourceError(f"invalid tool prompt JSON {resource}: {exc}") from exc
        if not isinstance(data, dict) or not data:
            raise PromptResourceError(f"tool prompt resource must be a nonempty object: {resource}")
        for name, entry in data.items():
            if not name or name != name.strip():
                raise PromptResourceError(f"invalid tool prompt name in {resource}: {name!r}")
            if name in prompts:
                raise PromptResourceError(f"duplicate tool prompt: {name}")
            if not isinstance(entry, dict) or set(entry) != {"description", "parameters"}:
                raise PromptResourceError(
                    f"tool prompt {name!r} must contain only description and parameters")
            _validate_text(entry["description"], f"tool prompt {name!r} description")
            parameters = entry["parameters"]
            if not isinstance(parameters, dict):
                raise PromptResourceError(f"tool prompt {name!r} parameters must be an object")
            for parameter, text in parameters.items():
                if not parameter or parameter != parameter.strip():
                    raise PromptResourceError(f"invalid parameter prompt name for {name}: {parameter!r}")
                _validate_text(text, f"parameter prompt {name}.{parameter}")
            prompts[name] = entry
    return prompts


def _tool_prompt(name: str) -> dict[str, Any]:
    try:
        return _tool_prompts()[name]
    except KeyError as exc:
        raise PromptResourceError(f"missing tool prompt: {name}") from exc


def tool_description(name: str) -> str:
    """Resolve one tool's overall description without exposing parameter text."""
    return _tool_prompt(name)["description"]


def _parameter_prompts(name: str, schema: Mapping[str, Any]) -> dict[str, str]:
    parameters = _tool_prompt(name)["parameters"]
    properties = schema.get("properties", {})
    missing = sorted(properties.keys() - parameters.keys())
    unknown = sorted(parameters.keys() - properties.keys())
    errors = []
    if missing:
        errors.append(f"missing parameter prompts for {name}: " + ", ".join(missing))
    if unknown:
        errors.append(f"unknown parameter prompts for {name}: " + ", ".join(unknown))
    if errors:
        raise PromptResourceError("; ".join(errors))
    return parameters


def tool_input_schema(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Add parameter descriptions to a copy; leave all input constraints intact."""
    parameters = _parameter_prompts(name, schema)
    result = deepcopy(schema)
    for parameter, text in parameters.items():
        result["properties"][parameter]["description"] = text
    return result


def validate_tool_prompts(definitions: Iterable[Mapping[str, Any]]) -> None:
    """Check all tool and parameter text before deployment switches narrow it."""
    prompts = _tool_prompts()
    tools = {}
    for tool in definitions:
        name = tool["name"]
        if name in tools:
            raise PromptResourceError(f"duplicate tool definition: {name}")
        tools[name] = tool
    missing = sorted(tools.keys() - prompts.keys())
    unknown = sorted(prompts.keys() - tools.keys())
    errors = []
    if missing:
        errors.append("missing tool prompts: " + ", ".join(missing))
    if unknown:
        errors.append("unknown tool prompts: " + ", ".join(unknown))
    if errors:
        raise PromptResourceError("; ".join(errors))
    for name, tool in tools.items():
        if tool.get("description") != prompts[name]["description"]:
            raise PromptResourceError(f"tool description does not match prompt resource: {name}")
        schema = tool["inputSchema"]
        for parameter, text in _parameter_prompts(name, schema).items():
            if schema["properties"][parameter].get("description") != text:
                raise PromptResourceError(
                    f"parameter description does not match prompt resource: {name}.{parameter}")
