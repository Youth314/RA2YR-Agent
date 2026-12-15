"""The fixed model-facing tool table: lifecycle tools plus ``game_python``.

Gameplay happens through ``game_python``; ``EnginePort`` itself does not
publish tools, and the catalog cannot be narrowed by deployment switches.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ra2yr_agent.prompts import tool_description, tool_input_schema


LIFECYCLE_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "register_match",
        "description": tool_description("register_match"),
        "inputSchema": tool_input_schema("register_match", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "get_seat_keys",
        "description": tool_description("get_seat_keys"),
        "inputSchema": tool_input_schema("get_seat_keys", {
            "type": "object",
            "properties": {"match": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        }),
    },
    {
        "name": "list_matches",
        "description": tool_description("list_matches"),
        "inputSchema": tool_input_schema("list_matches", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "start_match",
        "description": tool_description("start_match"),
        "inputSchema": tool_input_schema("start_match", {
            "type": "object",
            "properties": {"match": {"type": "string", "minLength": 1}},
            "required": ["match"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "stop_match",
        "description": tool_description("stop_match"),
        "inputSchema": tool_input_schema("stop_match", {
            "type": "object",
            "properties": {
                "match": {"type": "string", "minLength": 1},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["match"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "connect_seat",
        "description": tool_description("connect_seat"),
        "inputSchema": tool_input_schema("connect_seat", {
            "type": "object",
            "properties": {"key": {"type": "string", "minLength": 1}},
            "required": ["key"],
            "additionalProperties": False,
        }),
    },
)

SYSTEM_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "game_python",
        "description": tool_description("game_python"),
        "inputSchema": tool_input_schema("game_python", {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "file": {"type": "string"},
                "timeout_s": {"type": "number", "minimum": 1, "maximum": 120,
                              "default": 30},
                "reset": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        }),
    },
    {
        "name": "game_python_start",
        "description": tool_description("game_python_start"),
        "inputSchema": tool_input_schema("game_python_start", {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "file": {"type": "string"},
                "reset": {"type": "boolean", "default": False},
                "exclusive": {"type": "boolean", "default": True},
                "request_id": {"type": "string", "minLength": 1},
            },
            "additionalProperties": False,
        }),
    },
    {
        "name": "game_python_read",
        "description": tool_description("game_python_read"),
        "inputSchema": tool_input_schema("game_python_read", {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "minLength": 1},
                "cursor": {"type": "integer", "minimum": 0, "default": 0},
                "max_bytes": {"type": "integer", "minimum": 1,
                              "maximum": 262144, "default": 65536},
            },
            "required": ["run_id"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "game_python_cancel",
        "description": tool_description("game_python_cancel"),
        "inputSchema": tool_input_schema("game_python_cancel", {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "minLength": 1},
                "reason": {"type": "string"},
            },
            "required": ["run_id"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "game_python_current",
        "description": tool_description("game_python_current"),
        "inputSchema": tool_input_schema("game_python_current", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
)

SYSTEM_NAMES = frozenset(tool["name"] for tool in SYSTEM_TOOLS)


LIFECYCLE_NAMES = frozenset(tool["name"] for tool in LIFECYCLE_TOOLS)


@dataclass(frozen=True)
class ToolCatalog:
    """Everything the transport layer needs to answer list/call."""

    tools: tuple[dict[str, Any], ...]
    lifecycle: frozenset[str]
    system: frozenset[str]


def build_catalog() -> ToolCatalog:
    tools: list[dict[str, Any]] = [*LIFECYCLE_TOOLS, *SYSTEM_TOOLS]
    return ToolCatalog(
        tools=tuple(tools),
        lifecycle=LIFECYCLE_NAMES,
        system=SYSTEM_NAMES,
    )
