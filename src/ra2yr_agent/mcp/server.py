"""Small stdio MCP server exposing observations, player commands and process lifecycle."""

from __future__ import annotations

import json
import logging
import sys
from threading import RLock
from collections.abc import Mapping
from typing import Any, TextIO

from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.mcp.catalog import ToolCatalog, build_catalog
from ra2yr_agent.mcp.presentation import readable_value
from ra2yr_agent.prompts import mcp_instructions
from ra2yr_agent.runtime import GameProcessError


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576


class MCPServer:
    def __init__(self, engine_port: Any | None = None, game_manager: Any | None = None,
                 output: TextIO | None = None,
                 catalog: ToolCatalog | None = None,
                 registry: Any | None = None) -> None:
        self._engine_port = engine_port
        self._registry = registry
        self._game_manager = game_manager or self._registry_manager()
        self._output = output
        self._catalog = catalog or build_catalog()
        self._instructions = mcp_instructions()
        self._events_attached = False
        self._output_lock = RLock()

    def _games(self) -> Any:
        if self._game_manager is None:
            from ra2yr_agent.runtime import GameProcessManager

            self._game_manager = GameProcessManager()
        return self._game_manager

    def _registry_manager(self) -> Any | None:
        """The manager of the only seat, so lifecycle tools need no config."""
        if self._registry is None:
            return None
        seats = self._registry.seats()
        return seats[0].manager if len(seats) == 1 else None

    def _registry_port(self) -> Any:
        seats = self._registry.seats()
        if len(seats) != 1:
            raise GameProcessError(
                f"{len(seats)} seats are registered; attach to one seat before calling game tools")
        return self._registry.engine(seats[0])

    def _port(self) -> Any:
        if self._registry is not None:
            port = self._registry_port()
            port.set_notice_sink(self._notify)
            if not self._events_attached:
                self._catalog.install(port)
                self._events_attached = True
            return port
        if self._engine_port is None:
            from ra2yr_agent.engine_port import EnginePort

            self._engine_port = EnginePort(notice_sink=self._notify)
        else:
            self._engine_port.set_notice_sink(self._notify)
        if not self._events_attached:
            # Actions own the decision to notify; the catalog only wires them.
            self._catalog.install(self._engine_port)
            self._events_attached = True
        return self._engine_port

    def _notify(self, envelope: dict[str, Any]) -> None:
        """Write one Action or game-stream notice to the client stream."""
        self._write({
            "jsonrpc": "2.0",
            "method": "notifications/message",
            "params": {"level": "info", "logger": "ra2yr.notices", "data": envelope},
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
                    "instructions": self._instructions,
                }
            elif method == "ping":
                result = {}
            elif method == "logging/setLevel":
                # Accepted for protocol compatibility; emitted events are not filtered.
                result = {}
            elif method == "tools/list":
                result = {"tools": list(self._catalog.tools)}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return self._error(request_id, -32601, "Method not found")
        except (TypeError, ValueError) as exc:
            return self._error(request_id, -32602, str(exc))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        action = self._catalog.action(name) if isinstance(name, str) else None
        lifecycle = isinstance(name, str) and name in self._catalog.lifecycle
        if action is not None and not action.exposes_tool:
            return self._tool_error("unknown tool")
        if action is None and not lifecycle:
            if name in self._catalog.disabled:
                return self._tool_error(f'tool "{name}" is disabled by configuration')
            return self._tool_error("unknown tool")
        definition = next(tool for tool in self._catalog.tools if tool["name"] == name)
        arguments = params.get("arguments", {})
        if not isinstance(arguments, Mapping):
            return self._tool_error("arguments must be an object")
        unknown = set(arguments) - definition["inputSchema"]["properties"].keys()
        if unknown:
            return self._tool_error("unsupported argument(s): " + ", ".join(sorted(unknown)))
        missing = set(definition["inputSchema"].get("required", ())) - arguments.keys()
        if missing:
            return self._tool_error("missing argument(s): " + ", ".join(sorted(missing)))
        if action is None:
            try:
                value = self._lifecycle(name, arguments)
            except (ValueError, GameProcessError, RA2YRCppError) as exc:
                return self._tool_error(str(exc))
            except Exception:
                return self._tool_error("game process operation failed")
        else:
            try:
                if action.validate is not None:
                    action.validate(arguments)
                value = readable_value(action.invoke(self._port(), arguments))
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
                self._catalog.close()
                close_registry = getattr(self._registry, "close", None)
                if callable(close_registry):
                    close_registry()
                with self._output_lock:
                    self._output = None


def server_for_config(config_path) -> MCPServer:
    """One server bound to the instance described by ``config_path``.

    The service port comes from that instance's ``ra2yrcpp.json``, so the
    process manager and the tool connection always agree on the target.
    """
    from ra2yr_agent.engine_port import EnginePort
    from ra2yr_agent.runtime import GameProcessManager, load_config, target_directory
    from ra2yr_agent.runtime.process import service_port

    from ra2yr_agent.mcp.matches import INSTANCE_NAME, MatchRegistry

    target, _ = target_directory(load_config(config_path))
    if (target / INSTANCE_NAME).is_file():
        registry = MatchRegistry()
        registry.create([target])
        return MCPServer(registry=registry)
    return MCPServer(engine_port=EnginePort(port=service_port(target)),
                     game_manager=GameProcessManager(config_path))


def main(config_path=None) -> None:
    """Serve the stdio stream until the client closes it or the user stops us.

    Ctrl+C in a foreground run and a client that disappeared mid-reply are both
    ordinary shutdowns, not failures; the run loop still closes the engine port
    and the catalog on its way out.
    """
    try:
        (server_for_config(config_path) if config_path is not None else MCPServer()).run()
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:
        # The parent stopped reading; there is nowhere left to report this.
        pass


if __name__ == "__main__":
    main()
