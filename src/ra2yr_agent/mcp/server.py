"""Small stdio MCP server exposing read-only, visibility-clipped state."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any, TextIO

from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine.state import readable_value


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576

QUERY_TOOL = {
    "name": "query_units",
    "description": (
        "Query units in explored map cells. Visibility clipping is applied "
        "before owner and query filters; results never contain process pointers."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "owner_id": {"type": ["integer", "null"], "minimum": 0},
            "filters": {
                "type": "array",
                "maxItems": 10,
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {
                            "type": "string",
                            "enum": [
                                "owner_id",
                                "type_id",
                                "type_name",
                                "health",
                                "cell_x",
                                "cell_y",
                                "mission",
                                "on_map",
                                "in_limbo",
                            ],
                        },
                        "op": {"type": "string", "enum": ["eq", "in"]},
                        "value": {},
                    },
                    "required": ["field", "op", "value"],
                    "additionalProperties": False,
                },
            },
            "fields": {
                "type": "array",
                "minItems": 1,
                "uniqueItems": True,
                "items": {
                    "type": "string",
                    "enum": [
                        "owner_id",
                        "type_id",
                        "type_name",
                        "health",
                        "x",
                        "y",
                        "z",
                        "cell_x",
                        "cell_y",
                        "mission",
                        "on_map",
                        "in_limbo",
                    ],
                },
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        "additionalProperties": False,
    },
}


STATE_TOOL = {
    "name": "get_current_state",
    "description": (
        "Read current player money/power and explored on-map units/buildings. "
        "Enums include integer values and names. Unavailable rank/garrison data "
        "are null; reads are not atomic. No commands or runtime addresses."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer", "minimum": 1, "maximum": 1000, "default": 200,
                "description": "Separate cap for units and buildings; truncation is reported.",
            },
        },
        "additionalProperties": False,
    },
}


class MCPServer:
    def __init__(self, engine_port: Any | None = None) -> None:
        self._engine_port = engine_port

    def _port(self) -> Any:
        if self._engine_port is None:
            from ra2yr_agent.engine_port import EnginePort

            self._engine_port = EnginePort()
        return self._engine_port

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    @staticmethod
    def _tool_error(message: str) -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": message}],
            "isError": True,
        }

    def handle(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        method = message.get("method")
        request_id = message.get("id")
        notification = "id" not in message
        if not isinstance(method, str):
            return None if notification else self._error(request_id, -32600, "Invalid Request")
        if notification and method in {"notifications/initialized", "notifications/cancelled"}:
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
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "ra2yr-observation", "version": "0.1.0"},
                    "instructions": "Read-only observations; game commands are not exposed.",
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [QUERY_TOOL, STATE_TOOL]}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return self._error(request_id, -32601, "Method not found")
        except (TypeError, ValueError) as exc:
            return self._error(request_id, -32602, str(exc))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if name not in ("query_units", "get_current_state"):
            return self._tool_error("unknown tool")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, Mapping):
            return self._tool_error("arguments must be an object")
        allowed = {"limit"} if name == "get_current_state" else {"owner_id", "filters", "fields", "limit"}
        unknown = set(arguments) - allowed
        if unknown:
            return self._tool_error("unsupported argument(s): " + ", ".join(sorted(unknown)))
        try:
            if name == "get_current_state":
                value = readable_value(self._port().get_current_state(**dict(arguments)))
            else:
                value = self._port().query_units(**dict(arguments))
        except (ValueError, RA2YRCppError) as exc:
            return self._tool_error(str(exc))
        except Exception:
            return self._tool_error("observation query failed")
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                }
            ],
            "structuredContent": value,
            "isError": False,
        }

    def run(self, input_stream: TextIO | None = None, output_stream: TextIO | None = None) -> None:
        source = input_stream or sys.stdin
        sink = output_stream or sys.stdout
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
                sink.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                sink.flush()


def main() -> None:
    MCPServer().run()


if __name__ == "__main__":
    main()
