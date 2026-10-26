"""Model-facing text loaded from package resources, independently of the cwd."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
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
            raise PromptResourceError(f"duplicate tool prompt: {name}")
        result[name] = value
    return result


@cache
def mcp_instructions() -> str:
    """Return the instruction body, excluding the Markdown file's final newline."""
    text = _read_text(files(__package__).joinpath("mcp-instructions.md")).removesuffix("\n")
    if not text.strip():
        raise PromptResourceError("MCP instructions must not be blank")
    return text


@cache
def _tool_descriptions() -> dict[str, str]:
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
    descriptions: dict[str, str] = {}
    for resource in resources:
        try:
            data = json.loads(_read_text(resource), object_pairs_hook=_unique_object)
        except json.JSONDecodeError as exc:
            raise PromptResourceError(f"invalid tool prompt JSON {resource}: {exc}") from exc
        if not isinstance(data, dict) or not data:
            raise PromptResourceError(f"tool prompt resource must be a nonempty object: {resource}")
        for name, description in data.items():
            if not name or name != name.strip():
                raise PromptResourceError(f"invalid tool prompt name in {resource}: {name!r}")
            if not isinstance(description, str) or not description.strip():
                raise PromptResourceError(f"tool prompt {name!r} must be a nonblank string")
            if name in descriptions:
                raise PromptResourceError(f"duplicate tool prompt: {name}")
            descriptions[name] = description
    return descriptions


def tool_description(name: str) -> str:
    """Resolve one tool's description; never silently fall back to inline text."""
    try:
        return _tool_descriptions()[name]
    except KeyError as exc:
        raise PromptResourceError(f"missing tool prompt: {name}") from exc


def validate_tool_descriptions(definitions: Iterable[Mapping[str, Any]]) -> None:
    """Check the complete callable catalog before deployment switches narrow it."""
    descriptions = _tool_descriptions()
    tools = {tool["name"]: tool for tool in definitions}
    missing = sorted(tools.keys() - descriptions.keys())
    unknown = sorted(descriptions.keys() - tools.keys())
    errors = []
    if missing:
        errors.append("missing tool prompts: " + ", ".join(missing))
    if unknown:
        errors.append("unknown tool prompts: " + ", ".join(unknown))
    if errors:
        raise PromptResourceError("; ".join(errors))
    for name, tool in tools.items():
        if tool.get("description") != descriptions[name]:
            raise PromptResourceError(f"tool description does not match prompt resource: {name}")
