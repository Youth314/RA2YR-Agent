"""Small stdio MCP server exposing observations, player commands and process lifecycle."""

from __future__ import annotations

import json
import logging
import sys
from threading import RLock
from collections.abc import Mapping
from typing import Any, TextIO

from ra2yr_agent.engine.object_pool import BUILDING_FIELDS, UNIT_FIELDS, validate_query
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine.state import readable_value
from ra2yr_agent.runtime import GameProcessError


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576


def _query_tool(name: str, fields: frozenset[str]) -> dict[str, Any]:
    return {
        "name": name,
        "description": (
            "Check current frame and query pooled observations by ID, English type name, "
            "owner and visibility. Invisible records are last-seen, possibly destroyed; "
            "never hidden real-time data. Omitting fields returns a short default row; "
            "fields=['*'] returns every field, and naming fields also adds "
            "id/visible/observed_frame."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": ["integer", "null"], "minimum": 0},
                "type_name": {"type": ["string", "null"], "minLength": 1},
                "owner": {"oneOf": [{"enum": ["self"]}, {"type": "integer", "minimum": 0}, {"type": "null"}]},
                "visible": {"type": ["boolean", "null"], "default": True},
                "fields": {
                    "type": ["array", "null"], "uniqueItems": True,
                    "items": {"type": "string", "enum": sorted(fields) + ["*"]},
                },
            },
            "additionalProperties": False,
        },
    }


def _unit_order_tool(name: str, actions: list[str],
                     target_fields: dict[str, Any]) -> dict[str, Any]:
    target_description = (
        "x/y are map cell indices, not engine coordinates. " if "x" in target_fields else
        "target_id identifies a currently observed unit or building. " if "target_id" in target_fields else
        "No target or destination is required. deploy uses the unit's native deployment action. "
    )
    return {
        "name": name,
        "description": (
            f"Issue {', '.join(actions)} orders to currently observed, locally owned units "
            "using IDs from query_units. "
            f"{target_description}"
            "submitted=true acknowledges game-loop dispatch, NOT arrival, damage or task success. "
            "This is fire-and-forget: inspect subsequent observations yourself. "
            "Unknown or partial submission must not be automatically retried."
            + (" capture and repair both use the engineer enter/capture mission; the game "
               "decides whether the target is repaired or captured."
               if "capture" in actions else "")
        ),
        "inputSchema": {
            "type": "object",
            "required": ["unit_ids", "action", *target_fields],
            "properties": {
                "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                             "items": {"type": "integer", "minimum": 0}},
                "action": {"enum": actions},
                **target_fields,
            },
            "additionalProperties": False,
        },
    }


TOOLS = [
    {
        "name": "refresh_state",
        "description": "Probe game frame; refresh shared observations once per frame/roster, or force a refresh.",
        "inputSchema": {
            "type": "object", "properties": {"force": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_game_info",
        "description": "Read game stage/frame and public player roster, countries and defeat status. Unknown start positions are null.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_player_state",
        "description": "Read only the current player's identity, money and power, or player=null outside a game.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    _query_tool("query_units", UNIT_FIELDS),
    _query_tool("query_buildings", BUILDING_FIELDS),
    _unit_order_tool("order_units_to_cell", ["move", "attack_move"], {
        "x": {"type": "integer", "minimum": 0},
        "y": {"type": "integer", "minimum": 0},
    }),
    _unit_order_tool("order_units_to_target", ["attack", "capture", "repair"], {
        "target_id": {"type": "integer", "minimum": 0},
    }),
    _unit_order_tool("order_units", ["stop", "deploy"], {}),
    {
        "name": "list_buildable",
        "description": (
            "Ask the engine which types the current player can build right now. "
            "Verdicts come from the game's own CanBuild check, not from prerequisites alone; "
            "include_unavailable also reports unlocked-but-blocked types. "
            "line is the production line: different lines build in parallel, the same line "
            "queues one at a time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_unavailable": {"type": "boolean", "default": False},
                "kind": {
                    "oneOf": [
                        {"enum": ["building", "unit", "infantry", "aircraft"]},
                        {"type": "null"},
                    ]
                },
                "line": {
                    "oneOf": [
                        {"enum": ["structures", "defense", "infantry",
                                  "vehicles", "naval", "aircraft"]},
                        {"type": "null"},
                    ]
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_production_state",
        "description": (
            "Report the current player's six production lines in sidebar order. "
            "A line only has a factory while it is in use, so has_factory says whether the "
            "line is active right now; idle lines still appear with current=null. "
            "current is what the line is building, queue holds the items behind it, "
            "progress counts up to total, and ready_to_place marks a finished building "
            "that waits for place_building."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "produce",
        "description": (
            "Queue production of one type for the current player and return once the engine "
            "accepted the order, not when the item finishes. Units queue behind whatever the "
            "line already builds; buildings are produced one at a time and must be placed "
            "before the line starts another. Use get_production_state to follow progress and "
            "list_buildable to discover the accepted types."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "place_building",
        "description": (
            "Place a completed building on a legal cell. Without x and y the server searches "
            "outward from the centre of the player's base and lets the engine pick the first "
            "legal cell; with x and y it places at that cell index if the engine allows it. "
            "Only buildings waiting in get_production_state can be placed."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "x": {"type": ["integer", "null"]},
                "y": {"type": ["integer", "null"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "control_production",
        "description": (
            "Change one production line of the current player. suspend and resume pause and "
            "unpause the line, cancel_current abandons the item being built, remove_queued "
            "drops count items of the given type from the queue. Returns the updated line."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["action", "line"],
            "properties": {
                "action": {"enum": ["suspend", "resume", "cancel_current", "remove_queued"]},
                "line": {
                    "enum": ["structures", "defense", "infantry",
                             "vehicles", "naval", "aircraft"]
                },
                "type": {"type": ["string", "null"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "start_game",
        "description": (
            "Start the prepared game instance, or report the one already running. "
            "Starting the game does not start a match and has no effect on the current session."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_game_status",
        "description": (
            "Report the game process id, state and whether the observation service is ready. "
            "engine_ready means the port is listening, not that a match is in progress."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        },
    },
    {
        "name": "stop_game",
        "description": (
            "Close the game process. By default the window is asked to close and the call "
            "reports whether it exited; force=true terminates the process instead."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string", "minLength": 1},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["game_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "connect_game",
        "description": (
            "Attach the command channel to the game instance that is running now. "
            "Safe to call repeatedly. Call it after a game restart or after an error that "
            "says the connection is stale; the reply reports the instance id, whether the "
            "game changed, and the connection state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        },
    },
]

LIFECYCLE_TOOLS = frozenset({"start_game", "get_game_status", "stop_game", "connect_game"})


class MCPServer:
    def __init__(self, engine_port: Any | None = None, game_manager: Any | None = None,
                 output: TextIO | None = None) -> None:
        self._engine_port = engine_port
        self._game_manager = game_manager
        self._output = output
        self._events_attached = False
        self._output_lock = RLock()

    def _games(self) -> Any:
        if self._game_manager is None:
            from ra2yr_agent.runtime import GameProcessManager

            self._game_manager = GameProcessManager()
        return self._game_manager

    def _port(self) -> Any:
        if self._engine_port is None:
            from ra2yr_agent.engine_port import EnginePort

            self._engine_port = EnginePort()
        if not self._events_attached:
            self._engine_port.subscribe_events(self._notify)
            self._events_attached = True
        return self._engine_port

    def _notify(self, envelope: dict[str, Any]) -> None:
        """Write one server-initiated notification to the client stream."""
        self._write({
            "jsonrpc": "2.0",
            "method": "notifications/message",
            "params": {"level": "info", "logger": "ra2yr.events", "data": envelope},
        })

    def _write(self, message: dict[str, Any]) -> None:
        """Serialize notifications and tool replies through the same stream lock."""
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._output_lock:
            if self._output is not None:
                self._output.write(line)
                self._output.flush()

    def _start_events(self) -> None:
        try:
            start = getattr(self._port(), "start_events", None)
            if callable(start):
                start()
        except Exception as exc:
            # A missing engine build must not prevent MCP initialization/tools/list.
            logging.getLogger(__name__).warning("could not start RA2YR event receiver: %s", exc)

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    @staticmethod
    def _tool_error(message: str) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": message}], "isError": True}

    def handle(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        method = message.get("method")
        request_id = message.get("id")
        notification = "id" not in message
        if not isinstance(method, str):
            return None if notification else self._error(request_id, -32600, "Invalid Request")
        if notification and method == "notifications/initialized":
            if self._output is not None:
                self._start_events()
            return None
        if notification and method == "notifications/cancelled":
            return None
        if notification:
            return None
        params = message.get("params", {})
        if not isinstance(params, Mapping):
            return self._error(request_id, -32602, "params must be an object")
        try:
            if method == "initialize":
                version = params.get("protocolVersion")
                if version not in SUPPORTED_PROTOCOL_VERSIONS:
                    return self._error(request_id, -32602, "unsupported MCP protocol version")
                result = {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}, "logging": {}},
                    "serverInfo": {"name": "ra2yr-observation", "version": "0.1.0"},
                    "instructions": (
                        "Observations are read-only. produce, place_building and "
                        "control_production change the current player's production and buildings. "
                        "order_units_to_cell, order_units_to_target and order_units issue "
                        "commands to the current player's units without waiting for task outcomes. "
                        "These commands change the running match; they cannot act for other "
                        "players. start_game, get_game_status and stop_game only manage the "
                        "game process and change nothing inside a match."),
                }
            elif method == "ping":
                result = {}
            elif method == "logging/setLevel":
                # Accepted for protocol compatibility; emitted events are not filtered.
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return self._error(request_id, -32601, "Method not found")
        except (TypeError, ValueError) as exc:
            return self._error(request_id, -32602, str(exc))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        tool = next((item for item in TOOLS if item["name"] == name), None)
        if tool is None:
            return self._tool_error("unknown tool")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, Mapping):
            return self._tool_error("arguments must be an object")
        unknown = set(arguments) - tool["inputSchema"]["properties"].keys()
        if unknown:
            return self._tool_error("unsupported argument(s): " + ", ".join(sorted(unknown)))
        missing = set(tool["inputSchema"].get("required", ())) - arguments.keys()
        if missing:
            return self._tool_error("missing argument(s): " + ", ".join(sorted(missing)))
        if name in LIFECYCLE_TOOLS:
            try:
                value = self._lifecycle(name, arguments)
            except (ValueError, GameProcessError, RA2YRCppError) as exc:
                return self._tool_error(str(exc))
            except Exception:
                return self._tool_error("game process operation failed")
        else:
            try:
                if name in ("query_units", "query_buildings"):
                    validate_query(arguments.get("id"), arguments.get("type_name"),
                                   arguments.get("owner"), arguments.get("visible", True),
                                   arguments.get("fields"),
                                   kind="buildings" if name == "query_buildings" else "units")
                elif name == "refresh_state" and not isinstance(
                        arguments.get("force", False), bool):
                    raise ValueError("force must be a boolean")
                value = readable_value(getattr(self._port(), name)(**dict(arguments)))
            except (ValueError, RA2YRCppError) as exc:
                return self._tool_error(str(exc))
            except Exception:
                return self._tool_error("game operation failed")
        return {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}],
            "structuredContent": value,
            "isError": False,
        }

    def _lifecycle(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        manager = self._games()
        if name == "start_game":
            return manager.start()
        if name == "get_game_status":
            game_id = arguments.get("game_id")
            if game_id is not None and (not isinstance(game_id, str) or not game_id):
                raise ValueError("game_id must be a nonempty string")
            return manager.status(game_id)
        if name == "connect_game":
            game_id = arguments.get("game_id")
            if game_id is not None and (not isinstance(game_id, str) or not game_id):
                raise ValueError("game_id must be a nonempty string")
            status = manager.status(game_id)
            if status.get("game") is None:
                raise ValueError("no game is running; start it with start_game first")
            return {**status, "connection": self._port().attach_game()}
        game_id = arguments.get("game_id")
        if not isinstance(game_id, str) or not game_id:
            raise ValueError("game_id is required")
        force = arguments.get("force", False)
        if not isinstance(force, bool):
            raise ValueError("force must be a boolean")
        return manager.stop(game_id, force=force)

    def run(self, input_stream: TextIO | None = None, output_stream: TextIO | None = None) -> None:
        source = input_stream or sys.stdin
        sink = output_stream or sys.stdout
        with self._output_lock:
            self._output = sink
        try:
            for line in source:
                if len(line) > MAX_LINE_LENGTH:
                    response = self._error(None, -32700, "Message too large")
                else:
                    try:
                        message = json.loads(line)
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        response = self._error(None, -32700, "Parse error")
                    else:
                        response = self.handle(message)
                if response is not None:
                    self._write(response)
        finally:
            close = getattr(self._engine_port, "close", None)
            try:
                if callable(close):
                    close()
            finally:
                with self._output_lock:
                    self._output = None


def main() -> None:
    MCPServer().run()


if __name__ == "__main__":
    main()
