"""Small stdio MCP server exposing observations, player commands and process lifecycle."""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time

from ra2yr_agent.observability import record, trace_context
from pathlib import Path
from threading import RLock
from collections.abc import Mapping
from typing import Any, TextIO

from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.mcp.catalog import ToolCatalog, build_catalog
from ra2yr_agent.mcp.callbacks import (CALLBACK_OUTPUT_TAIL_CHARS,
                                       CallbackRegistry)
from ra2yr_agent.mcp.event_catalog import event_perception
from ra2yr_agent.mcp.event_timeline import EventTimelineManager
from ra2yr_agent.mcp.events import EventHub
from ra2yr_agent.mcp.errors import (ToolError, game_disconnected, match_ended,
                                   run_limit, run_unknown, seat_closed,
                                   seat_key_invalid, seat_not_bound, seat_taken_over,
                                   seat_unknown)
from ra2yr_agent.mcp.matches import MatchError
from ra2yr_agent.mcp.router import SessionRouter
from ra2yr_agent.prompts import mcp_instructions
from ra2yr_agent.seat_lease import SeatWriteGate
from ra2yr_agent.runtime import GameProcessError


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576


#: Request metadata key carrying the calling session, set by the client plugin.
CLIENT_META = "ra2yr/client"

#: Request metadata key naming the session workspace `game_python` may use.
WORKSPACE_META = "ra2yr/workspace"

#: A seat cannot be resolved before the settings page has registered a match.
NO_MATCH_MESSAGE = ("当前还没有注册对局；请让用户在设置页注册对局，"
                    "取得席位钥匙后用 connect_seat 接管。")


class MCPServer:
    def __init__(self, engine_port: Any | None = None,
                 output: TextIO | None = None,
                 catalog: ToolCatalog | None = None,
                 registry: Any | None = None,
                 config_path: Any | None = None) -> None:
        self._engine_port = engine_port
        self._registry = registry
        self._config_path = config_path
        self._output = output
        self._catalog = catalog or build_catalog()
        self._instructions = mcp_instructions()
        self._events_attached = False
        self._output_lock = RLock()
        self._seat_locks: dict[str, RLock] = {}
        self._seat_locks_guard = RLock()
        self._game_runners: dict[str, Any] = {}
        self._game_runners_guard = RLock()
        self._events = EventHub(self._notify_client,
                                perception=event_perception)
        self._callbacks = CallbackRegistry(self._start_callback_run)
        self._timelines = EventTimelineManager()
        self._timeline_ports: dict[int, Any] = {}
        self._event_ports: set[int] = set()
        self._event_clients: dict[int, str] = {}
        self._router = SessionRouter(name="ra2yr")
        self._fallback_gate = SeatWriteGate()
        self._monitor_unsubscribe = None
        monitor = getattr(registry, "monitor", None) if registry is not None else None
        subscribe = getattr(monitor, "subscribe", None)
        if callable(subscribe):
            try:
                self._monitor_unsubscribe = subscribe(self._on_seat_status)
            except Exception:  # noqa: BLE001 - monitoring is best effort
                logging.getLogger(__name__).exception(
                    "could not subscribe to the seat monitor")

    @staticmethod
    def _client(params: Mapping[str, Any]) -> str | None:
        """The calling session, carried out of band so models cannot set it."""
        meta = params.get("_meta")
        if not isinstance(meta, Mapping):
            return None
        value = meta.get(CLIENT_META)
        return value if isinstance(value, str) and value else None

    def _notify_client(self, client: str, envelope: dict[str, Any]) -> None:
        self._notify({**envelope, "target": client})

    def _bind_timeline_events(self, port: Any, seat: Any) -> None:
        """Install one raw-event observer for this seat's capture."""
        key = id(port)
        if key in self._timeline_ports:
            return
        subscribe = getattr(port, "subscribe_events", None)
        if not callable(subscribe):
            return

        def handle(envelope: dict[str, Any], seat: Any = seat) -> None:
            self._timelines.record(seat, envelope)

        try:
            subscribe(handle)
        except Exception as error:  # noqa: BLE001 - timeline is auxiliary
            logging.getLogger(__name__).warning(
                "could not subscribe the event timeline: %s", error)
            return
        self._timeline_ports[key] = port

    def _bind_events(self, port: Any, client: str | None) -> None:
        if not client or not hasattr(port, "subscribe_events"):
            return
        key = id(port)
        self._event_clients[key] = client
        if key in self._event_ports:
            return

        def handle(envelope: dict[str, Any], key: int = key) -> None:
            target = self._event_clients.get(key)
            if target:
                self._events.handle(target, envelope)
                self._callbacks.handle(target, envelope)

        port.subscribe_events(handle)
        self._event_ports.add(key)

    def _notify_seat(self, seat: Any, envelope: dict[str, Any]) -> None:
        """Deliver one seat's notice to its current holder before lifecycle cleanup."""
        match_id = self._registry.match_of(seat) if self._registry is not None else ""
        holder = seat.binding.holder
        notice = envelope.get("notice")
        if holder is not None and not (
                isinstance(notice, str) and self._events.is_muted(holder, notice)):
            self._notify({**envelope, "target": holder, "match": match_id})
        if envelope.get("notice") == "match_ended":
            if holder is not None:
                self._drop_game_python(holder)
            if self._registry is not None:
                if self._registry.mark_ended(seat):
                    self._timelines.end_match(match_id, "match_ended")

    def _seat_context(self, client: str | None) -> dict[str, Any]:
        """Identity fields shared by seat errors, from the binding or its displacement."""
        if self._registry is None:
            return {}
        seat = self._registry.seat_of(client)
        if seat is None:
            displaced = self._registry.displaced(client)
            if displaced is None:
                return {}
            return {"match_id": displaced.get("match_id"),
                    "seat_id": displaced.get("seat_id"),
                    "seat_index": displaced.get("seat_index")}
        return {"match_id": self._registry.match_of(seat),
                "seat_id": getattr(seat.manager, "seat_id", None),
                "seat_index": seat.index}

    def _bound_seat(self, client: str | None) -> Any:
        """Resolve a caller's bound seat without creating an engine connection."""
        if self._registry is None:
            return None
        seats = self._registry.seats()
        if not seats:
            raise seat_unknown(NO_MATCH_MESSAGE)
        if client is None:
            raise seat_not_bound("the caller identity is missing; connect_seat needs it")
        seat = self._registry.seat_of(client)
        if seat is None:
            displaced = self._registry.displaced(client)
            if displaced is not None:
                raise seat_taken_over(
                    "你的席位已被接管，密钥已换发。不要重试；停止该席位的操作并向用户报告。",
                    match_id=displaced.get("match_id"),
                    seat_id=displaced.get("seat_id"),
                    seat_index=displaced.get("seat_index"))
            raise seat_not_bound("当前会话还没有绑定席位；先调用 connect_seat。")
        match_id = self._registry.match_of(seat)
        match = self._registry.get(match_id)
        if seat.index in match.ended_seats:
            raise match_ended(
                "本席位所在对局已结束；请让用户在设置页重新注册并启动对局，"
                "之后用新钥匙 connect_seat。",
                match_id=match_id, seat_id=getattr(seat.manager, "seat_id", None),
                seat_index=seat.index)
        return seat

    def _match_info_for(self, client: str | None) -> dict[str, Any]:
        """Read prepared match metadata through the caller's bound seat."""
        from ra2yr_agent.mcp.game_python import GamePythonError

        if self._registry is None:
            raise GamePythonError("match information is unavailable without a match registry")
        try:
            seat = self._bound_seat(client)
        except ToolError as error:
            raise GamePythonError(error.message) from error
        if seat is None:
            raise GamePythonError("no game seat is bound: call connect_seat first")
        reader = getattr(self._registry, "match_info", None)
        if not callable(reader):
            raise GamePythonError("match information is unavailable")
        try:
            setup = reader(seat)
        except (MatchError, GameProcessError) as error:
            raise GamePythonError(str(error)) from error
        if not isinstance(setup, Mapping):
            raise GamePythonError("match information is unavailable")
        result = dict(setup)
        result["match_id"] = self._registry.match_of(seat)
        return result

    def _map_source_for(self, client: str | None) -> dict[str, Any]:
        """Read the bound seat's prepared map bytes for the renderer."""
        from ra2yr_agent.map_render.service import MAX_MAP_INPUT_BYTES
        from ra2yr_agent.mcp.game_python import GamePythonError

        if self._registry is None:
            raise GamePythonError("map rendering is unavailable without a match registry")
        try:
            info = self._match_info_for(client)
            seat = self._bound_seat(client)
        except ToolError as error:
            raise GamePythonError(error.message) from error
        if seat is None:
            raise GamePythonError("no game seat is bound: call connect_seat first")
        map_info = info.get("map") if isinstance(info, Mapping) else None
        expected = map_info.get("sha256") if isinstance(map_info, Mapping) else None
        if (not isinstance(expected, str) or len(expected) != 64
                or any(character not in "0123456789abcdef" for character in expected)):
            raise GamePythonError(
                "prepared map information is unavailable; re-prepare the match")
        target = getattr(seat, "target", None)
        if target is None:
            raise GamePythonError(
                "prepared map file is unavailable; re-prepare the match")
        path = Path(target) / "spawnmap.ini"
        try:
            if path.is_symlink() or not path.is_file():
                raise GamePythonError(
                    "prepared map file is unavailable; re-prepare the match")
            if path.stat().st_size > MAX_MAP_INPUT_BYTES:
                raise GamePythonError("prepared map file exceeds the map-render budget")
            data = path.read_bytes()
        except OSError as error:
            raise GamePythonError(f"cannot read prepared map file: {error}") from error
        if hashlib.sha256(data).hexdigest() != expected:
            raise GamePythonError(
                "prepared map file no longer matches instance metadata; re-prepare the match")
        match_id = info.get("match_id")
        if not isinstance(match_id, str) or not match_id:
            match_id = self._registry.match_of(seat)
        return {"match_id": match_id, "map_sha256": expected, "map_bytes": data}

    def _seat_engine_ready(self, seat: Any) -> bool:
        """Whether the monitored process record says the game reached its service port."""
        monitor = (getattr(self._registry, "monitor", None)
                   if self._registry is not None else None)
        try:
            if monitor is not None:
                # Identity probes and event-stream starts need the live view,
                # not a snapshot that may be a poll interval old.
                status = monitor.refresh(seat)
            else:
                status = seat.manager.status()
        except Exception:  # noqa: BLE001 - an unreadable process is simply not ready
            return False
        game = status.get("game") if isinstance(status, Mapping) else None
        return (isinstance(status, Mapping) and status.get("state") == "running"
                and isinstance(game, Mapping) and bool(game.get("engine_ready")))

    def _seat_port(self, client: str | None) -> Any:
        seat = self._bound_seat(client)
        if seat is None:
            raise seat_unknown(NO_MATCH_MESSAGE)
        port = self._registry.engine(seat)
        self._bind_timeline_events(port, seat)
        self._bind_events(port, client)
        port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
        start = getattr(port, "start_events", None)
        if callable(start):
            start()
        return port

    def _port(self, client: str | None = None) -> Any:
        if self._registry is not None:
            return self._seat_port(client)
        if self._engine_port is None:
            from ra2yr_agent.engine_port import EnginePort

            port = None
            if self._config_path is not None:
                from ra2yr_agent.runtime.instance import service_port_of

                try:
                    port = service_port_of(self._current_config())
                except (GameProcessError, ValueError) as error:
                    logging.getLogger(__name__).warning(
                        "cannot read the configured port: %s", error)
            self._engine_port = (EnginePort(notice_sink=self._notify, port=port)
                                 if port is not None
                                 else EnginePort(notice_sink=self._notify))
        else:
            self._engine_port.set_notice_sink(self._notify)
        if not self._events_attached:
            self._events_attached = True
            start = getattr(self._engine_port, "start_events", None)
            if callable(start):
                try:
                    start()
                except Exception as exc:  # noqa: BLE001 - a missing build must not fail tools
                    logging.getLogger(__name__).warning(
                        "could not start RA2YR event receiver: %s", exc)
        return self._engine_port

    def _notify(self, envelope: dict[str, Any]) -> None:
        """Write one game-stream notice to the client stream."""
        self._write({
            "jsonrpc": "2.0",
            "method": "notifications/message",
            "params": {"level": "info", "logger": "ra2yr.notices", "data": envelope},
        })

    def _write(self, message: dict[str, Any]) -> None:
        """Serialize notifications and tool replies through the same stream lock."""
        line = self._encode(message, ensure_ascii=False)
        with self._output_lock:
            sink = self._output
            if sink is None:
                return
            try:
                sink.write(line)
                sink.flush()
            except UnicodeEncodeError:
                # A lone surrogate cannot travel as UTF-8; escaping it keeps the
                # reply valid JSON and the stream alive.
                sink.write(self._encode(message, ensure_ascii=True))
                sink.flush()

    @staticmethod
    def _encode(message: dict[str, Any], *, ensure_ascii: bool) -> str:
        return json.dumps(message, ensure_ascii=ensure_ascii, separators=(",", ":")) + "\n"

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    @staticmethod
    def _tool_error(error: str | ToolError) -> dict[str, Any]:
        if isinstance(error, ToolError):
            return {"content": [{"type": "text",
                                  "text": f"{error.code}: {error.message}"}],
                    "structuredContent": error.structured(), "isError": True}
        return {"content": [{"type": "text", "text": error}], "isError": True}

    def handle(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        method = message.get("method")
        request_id = message.get("id")
        notification = "id" not in message
        if not isinstance(method, str):
            return None if notification else self._error(request_id, -32600, "Invalid Request")
        if notification and method == "notifications/initialized":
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
                    "capabilities": {"tools": {"listChanged": True}, "logging": {}},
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
        except Exception:  # noqa: BLE001 - one bad request must not end the session
            logging.getLogger(__name__).exception("request failed")
            return self._error(request_id, -32603, "internal error")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        meta = params.get("_meta", {})
        requested_trace = meta.get("ra2yr_trace_id") if isinstance(meta, Mapping) else None
        name = params.get("name")
        read_only = isinstance(name, str) and name.startswith(("get_", "query_", "list_"))
        started = time.monotonic()
        with trace_context(requested_trace):
            record("rpc.begin", command=name, read_only=read_only)
            try:
                result = self._dispatch_tool(params)
            except Exception as exc:
                record("rpc.error", command=name, error_code=type(exc).__name__,
                       duration_ms=(time.monotonic()-started)*1000)
                raise
            failed = bool(result.get("isError"))
            record("rpc.end", command=name, result="error" if failed else "received",
                   duration_ms=(time.monotonic()-started)*1000)
            return result

    def _dispatch_tool(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        lifecycle = isinstance(name, str) and name in self._catalog.lifecycle
        system = isinstance(name, str) and name in self._catalog.system
        if not lifecycle and not system:
            return self._tool_error("unknown tool")
        definition = next(tool for tool in self._catalog.tools if tool["name"] == name)
        arguments = params.get("arguments", {})
        if not isinstance(arguments, Mapping):
            return self._tool_error(ToolError(
                "invalid_arguments", "arguments must be an object",
                retryable=False, action="fix_arguments"))
        schema = definition["inputSchema"]
        unknown = set(arguments) - schema.get("properties", {}).keys()
        if unknown and schema.get("additionalProperties", True) is False:
            return self._tool_error(ToolError(
                "invalid_arguments",
                "unsupported argument(s): " + ", ".join(sorted(unknown)),
                retryable=False, action="fix_arguments"))
        missing = set(definition["inputSchema"].get("required", ())) - arguments.keys()
        if missing:
            return self._tool_error(ToolError(
                "invalid_arguments", "missing argument(s): " + ", ".join(sorted(missing)),
                retryable=False, action="fix_arguments"))
        client = self._client(params)
        meta = params.get("_meta", {})
        workspace = meta.get(WORKSPACE_META) if isinstance(meta, Mapping) else None
        try:
            if system:
                if name == "game_python":
                    value = self._game_python(arguments, client, workspace)
                else:
                    value = self._game_python_control(
                        name, arguments, client, workspace)
            else:
                value = self._lifecycle(name, arguments, client, workspace)
        except ToolError as exc:
            return self._tool_error(exc)
        except MatchError as exc:
            if name == "connect_seat":
                return self._tool_error(seat_key_invalid(str(exc)))
            return self._tool_error(str(exc))
        except RA2YRCppError as exc:
            if isinstance(exc.__cause__, OSError):
                return self._tool_error(
                    game_disconnected(str(exc), **self._seat_context(client)))
            return self._tool_error(str(exc))
        except (ValueError, GameProcessError) as exc:
            return self._tool_error(str(exc))
        except Exception as error:  # noqa: BLE001 - keep the stream alive
            logging.getLogger(__name__).exception("game process operation failed")
            return self._tool_error(f"game process operation failed: {type(error).__name__}")
        # Only the synchronous compatibility tool reports a failed script as a
        # failed call; a background run's terminal status is data from read.
        failed = (name == "game_python" and isinstance(value, Mapping)
                  and value.get("status") in {"error", "timeout"})
        result = {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}],
            "isError": failed,
        }
        # structuredContent is a record in the MCP schema; a list or scalar would
        # make strict clients reject the whole result.
        if isinstance(value, Mapping):
            result["structuredContent"] = value
        return result

    def close(self) -> None:
        """Stop workers and event subscriptions; safe to call twice."""
        unsubscribe, self._monitor_unsubscribe = self._monitor_unsubscribe, None
        if unsubscribe is not None:
            try:
                unsubscribe()
            except Exception:  # noqa: BLE001 - a dead monitor needs no cleanup
                logging.getLogger(__name__).exception(
                    "could not unsubscribe from the seat monitor")
        self._timelines.close("server_closed")
        with self._game_runners_guard:
            runners, self._game_runners = list(self._game_runners.values()), {}
        for _port, _workspace, runner in runners:
            runner.close()
        self._callbacks.close()
        try:
            self._router.close()
        except Exception:
            pass
        if self._registry is not None:
            try:
                seats = self._registry.seats()
            except Exception:  # noqa: BLE001 - a partial registry still closes
                seats = []
            for seat in seats:
                gate = getattr(seat, "write_gate", None)
                close_gate = getattr(gate, "close", None)
                if callable(close_gate):
                    try:
                        close_gate()
                    except Exception:  # noqa: BLE001 - best effort shutdown
                        pass
        if self._registry is not None:
            close_registry = getattr(self._registry, "close", None)
            if callable(close_registry):
                try:
                    close_registry()
                except Exception:  # noqa: BLE001 - best effort shutdown
                    logging.getLogger(__name__).exception(
                        "could not close the match registry")
        self._fallback_gate.close()

    def _gate_for(self, client: str | None) -> SeatWriteGate:
        """The seat's write lease, or the server's fallback without a registry."""
        if self._registry is not None:
            seat = self._registry.seat_of(client)
            if seat is not None:
                return seat.write_gate
        return self._fallback_gate

    def _drop_game_python(self, client: str | None, *,
                          reason: str | None = None) -> None:
        key = client or "<anonymous>"
        if hasattr(self, "_callbacks"):
            # Callback registrations belong to the session and survive a seat
            # change; queued events belong to the old seat and do not.
            self._callbacks.clear_pending(key)
        with self._game_runners_guard:
            entry = self._game_runners.pop(key, None)
        if entry is not None:
            entry[2].close(reason=reason)
        if hasattr(self, "_events"):
            # Subscriptions and mutes belong to the session and survive a seat
            # change; recorded facts belong to the old seat and do not.
            self._events.clear_ledger(key)

    def _on_seat_status(self, seat: Any, old: Any, new: Any) -> None:
        """Cancel a holder's runs when its game was seen running and now stopped."""
        try:
            old_state = old.get("state") if isinstance(old, Mapping) else None
            new_state = new.get("state") if isinstance(new, Mapping) else None
            if old_state not in ("running", "starting") or new_state != "stopped":
                return
            binding = getattr(seat, "binding", None)
            holder = getattr(binding, "holder", None)
            if holder:
                # Keep the runner (and its terminal records) so the holder can
                # still read the cancellations; a later run spawns workers.
                self._callbacks.clear_pending(holder)
                self._cancel_game_python(holder, reason="the game stopped")
        except Exception:  # noqa: BLE001 - monitor callbacks must never raise
            logging.getLogger(__name__).exception(
                "seat stopped but its game_python runs could not be cancelled")

    def _cancel_game_python(self, client: str | None, *, reason: str) -> list[Any]:
        """Cancel every active run for the client, keeping the runner."""
        runner = self._control_runner(client)
        if runner is None:
            return []
        try:
            return runner.cancel_all(reason)
        except Exception:  # noqa: BLE001 - an already settled run needs no cancel
            logging.getLogger(__name__).exception(
                "could not cancel the game_python runs of a stopped seat")
            return []

    def _drop_game_python_for_seats(self, seats: Any) -> None:
        """Close each seat holder's runner; cancels any active run."""
        for seat in seats:
            holder = getattr(getattr(seat, "binding", None), "holder", None)
            if holder is not None:
                self._drop_game_python(holder)

    def _drop_game_python_for_match(self, match: Any) -> None:
        self._drop_game_python_for_seats(getattr(match, "seats", ()))

    def _seat_lock(self, client: str | None) -> RLock:
        key = client or "<anonymous>"
        with self._seat_locks_guard:
            return self._seat_locks.setdefault(key, RLock())

    @staticmethod
    def _session_workspace(workspace: str | None) -> Path | None:
        if workspace is None:
            return None
        if not isinstance(workspace, str) or workspace == "":
            raise ToolError("invalid_arguments",
                            "session workspace must be a non-empty path",
                            retryable=False, action="fix_arguments")
        candidate = Path(workspace)
        if not candidate.is_absolute() or not candidate.is_dir():
            raise ToolError(
                "invalid_arguments",
                "session workspace must be an existing absolute directory",
                retryable=False, action="fix_arguments")
        return candidate

    def _runner_workspace(self, client: str | None,
                          session_workspace: Path | None) -> Path:
        """The workspace this client's runner uses: session first, then per seat."""
        from ra2yr_agent.mcp.game_python import workspace_for
        from ra2yr_agent.paths import AgentHome
        home = AgentHome.from_env(required=False)
        root = home.root if home is not None else Path.home() / ".ra2yr-agent"
        seat = self._registry.seat_of(client) if self._registry is not None else None
        key = f"seat-{seat.index}" if seat is not None else "default"
        return session_workspace or workspace_for(root, key)

    def _runner_for(self, client: str | None,
                    session_workspace: Path | None) -> Any:
        """Find or replace this client's runner; caller holds the seat lock."""
        from ra2yr_agent.mcp.game_python import GamePythonRunner

        seat = self._registry.seat_of(client) if self._registry is not None else None
        # A session without a seat (or before the match starts) can still run
        # game_python for the read-only documents; game calls then fail at the
        # port, so only the missing-seat errors are swallowed here.
        try:
            port = self._port(client)
        except ToolError as error:
            if error.code not in ("seat_unknown", "seat_not_bound"):
                raise
            port = None
        runner_workspace = self._runner_workspace(client, session_workspace)
        runner_key = client or "<anonymous>"
        previous = None
        with self._game_runners_guard:
            entry = self._game_runners.get(runner_key)
            if (entry is None or entry[0] is not port
                    or entry[1] != runner_workspace):
                if entry is not None:
                    previous = entry[2]
                entry = (port, runner_workspace, GamePythonRunner(
                    port, runner_workspace,
                    events=self._events, callbacks=self._callbacks,
                    client=client,
                    prepare_layout=session_workspace is None,
                    gate=self._gate_for(client),
                    match_info=lambda: self._match_info_for(client),
                    map_source=lambda: self._map_source_for(client),
                    on_run_end=self._run_ended))
                self._game_runners[runner_key] = entry
            runner = entry[2]
        if previous is not None:
            previous.close()
        return runner

    def _control_runner(self, client: str | None) -> Any:
        key = client or "<anonymous>"
        with self._game_runners_guard:
            entry = self._game_runners.get(key)
        return entry[2] if entry is not None else None

    def _run_ended(self, record: Any) -> None:
        """Report a finished callback run back to the session's registry."""
        if getattr(record, "kind", None) != "callback":
            return
        client = getattr(record, "client", None)
        if not client:
            return
        with record.lock:
            chunks = list(record.chunks)

        def tail(stream: str) -> str:
            parts = []
            size = 0
            for chunk in reversed(chunks):
                if chunk.stream != stream:
                    continue
                parts.append(chunk.text)
                size += len(chunk.text)
                if size >= CALLBACK_OUTPUT_TAIL_CHARS:
                    break
            return "".join(reversed(parts))[-CALLBACK_OUTPUT_TAIL_CHARS:]

        started = getattr(record, "started_at", None)
        ended = getattr(record, "ended_at", None)
        duration_ms = ((ended - started) * 1000.0
                       if isinstance(started, (int, float))
                       and isinstance(ended, (int, float)) else None)
        self._callbacks.run_finished(
            client, record.callback, record.run_id, record.status,
            record.exception, stdout_tail=tail("stdout"),
            stderr_tail=tail("stderr"), duration_ms=duration_ms)

    def _start_callback_run(self, client: str, name: str, file: str,
                            workspace: Path, event: Mapping[str, Any],
                            timeout_s: float) -> str:
        """Start one callback run through the session's current runner."""
        with self._seat_lock(client):
            runner = self._runner_for(client, Path(workspace))
        started = runner.start(
            code=None, file=file, kind="callback", callback=name,
            event=event, timeout_s=timeout_s)
        return started["run_id"]

    @staticmethod
    def _required_text(arguments: Mapping[str, Any], name: str) -> str:
        value = arguments.get(name)
        if not isinstance(value, str) or not value:
            raise ToolError("invalid_arguments",
                            f"{name} must be a nonempty string",
                            retryable=False, action="fix_arguments")
        return value

    def _game_python(self, arguments: Mapping[str, Any],
                     client: str | None = None,
                     workspace: str | None = None) -> dict[str, Any]:
        """Execute model code in an isolated worker with read-only game access."""
        from ra2yr_agent.mcp.game_python import (GamePythonError,
                                                 RunnerClosedError,
                                                 RunLimitError)
        from ra2yr_agent.seat_lease import SeatClosedError

        code = arguments.get("code")
        file = arguments.get("file")
        if (code is None) == (file is None):
            raise ToolError("invalid_arguments",
                            "exactly one of code or file is required",
                            retryable=False, action="fix_arguments")
        if code is not None and not isinstance(code, str):
            raise ToolError("invalid_arguments", "code must be a string",
                            retryable=False, action="fix_arguments")
        if file is not None and not isinstance(file, str):
            raise ToolError("invalid_arguments", "file must be a string",
                            retryable=False, action="fix_arguments")
        session_workspace = self._session_workspace(workspace)
        with self._seat_lock(client):
            runner = self._runner_for(client, session_workspace)
        timeout = arguments.get("timeout_s", 30)
        try:
            return runner.run(
                code=code, file=file, timeout_s=float(timeout))
        except TimeoutError as error:
            raise ToolError("timeout", str(error), retryable=False,
                            action="stop",
                            **self._seat_context(client)) from error
        except RunLimitError as error:
            raise run_limit(
                f"该席位同时最多运行 {error.limit} 个 {error.kind} run，"
                f"当前活动: {', '.join(error.active) or '无'}；等待或取消后再试",
                active_runs=error.active) from error
        except SeatClosedError as error:
            raise seat_closed(
                f"该席位的写入租约已关闭，需要重新开始对局: {error}",
                **self._seat_context(client)) from error
        except RunnerClosedError as error:
            raise seat_closed(str(error), **self._seat_context(client)) from error
        except (ValueError, GamePythonError) as error:
            raise ToolError("invalid_arguments", str(error), retryable=False,
                            action="fix_arguments",
                            **self._seat_context(client)) from error

    def _game_python_control(self, name: str, arguments: Mapping[str, Any],
                             client: str | None,
                             workspace: str | None) -> dict[str, Any]:
        """Internal run-handle tools used by the job adapter, not the model."""
        from ra2yr_agent.mcp.game_python import (DEFAULT_READ_BYTES,
                                                 GamePythonError, RunnerClosedError,
                                                 RunLimitError, RunUnknownError)
        from ra2yr_agent.seat_lease import SeatClosedError

        if name == "game_python_start":
            code = arguments.get("code")
            file = arguments.get("file")
            if (code is None) == (file is None):
                raise ToolError("invalid_arguments",
                                "exactly one of code or file is required",
                                retryable=False, action="fix_arguments")
            if code is not None and not isinstance(code, str):
                raise ToolError("invalid_arguments", "code must be a string",
                                retryable=False, action="fix_arguments")
            if file is not None and not isinstance(file, str):
                raise ToolError("invalid_arguments", "file must be a string",
                                retryable=False, action="fix_arguments")
            exclusive = arguments.get("exclusive", False)
            if not isinstance(exclusive, bool):
                raise ToolError("invalid_arguments",
                                "exclusive must be a boolean",
                                retryable=False, action="fix_arguments")
            request_id = arguments.get("request_id")
            if request_id is not None and (
                    not isinstance(request_id, str) or not request_id):
                raise ToolError("invalid_arguments",
                                "request_id must be a nonempty string",
                                retryable=False, action="fix_arguments")
            session_workspace = self._session_workspace(workspace)
            with self._seat_lock(client):
                runner = self._runner_for(client, session_workspace)
            try:
                return runner.start(
                    code=code, file=file, exclusive=exclusive,
                    request_id=request_id)
            except RunLimitError as error:
                raise run_limit(
                    f"该席位同时最多运行 {error.limit} 个 {error.kind} run，"
                    f"当前活动: {', '.join(error.active) or '无'}；"
                    "等待或取消后再试",
                    active_runs=error.active) from error
            except SeatClosedError as error:
                raise seat_closed(
                    f"该席位的写入租约已关闭，需要重新开始对局: {error}",
                    **self._seat_context(client)) from error
            except RunnerClosedError as error:
                raise seat_closed(str(error),
                                  **self._seat_context(client)) from error
            except (ValueError, GamePythonError) as error:
                raise ToolError("invalid_arguments", str(error),
                                retryable=False,
                                action="fix_arguments") from error
        runner = self._control_runner(client)
        if name == "game_python_current":
            request_id = arguments.get("request_id")
            if request_id is not None and (
                    not isinstance(request_id, str) or not request_id):
                raise ToolError("invalid_arguments",
                                "request_id must be a nonempty string",
                                retryable=False, action="fix_arguments")
            if runner is None:
                result: dict[str, Any] = {"runs": []}
                if request_id is not None:
                    result.update(request_id=request_id, run_id=None,
                                  status="missing", run=None)
                return result
            try:
                return runner.current(request_id)
            except ValueError as error:
                raise ToolError("invalid_arguments", str(error),
                                retryable=False,
                                action="fix_arguments") from error
        if name == "game_python_read":
            run_id = self._required_text(arguments, "run_id")
            if runner is None:
                raise run_unknown(f"unknown game_python run: {run_id}",
                                  run_id=run_id)
            try:
                return runner.read(
                    run_id, arguments.get("cursor", 0),
                    arguments.get("max_bytes", DEFAULT_READ_BYTES))
            except RunUnknownError as error:
                raise run_unknown(str(error), run_id=run_id) from error
            except ValueError as error:
                raise ToolError("invalid_arguments", str(error),
                                retryable=False,
                                action="fix_arguments") from error
        if name == "game_python_cancel":
            run_id = self._required_text(arguments, "run_id")
            reason = arguments.get("reason")
            if reason is not None and not isinstance(reason, str):
                raise ToolError("invalid_arguments",
                                "reason must be a string",
                                retryable=False, action="fix_arguments")
            if runner is None:
                raise run_unknown(f"unknown game_python run: {run_id}",
                                  run_id=run_id)
            try:
                return runner.cancel(run_id, reason)
            except RunUnknownError as error:
                raise run_unknown(str(error), run_id=run_id) from error
            except ValueError as error:
                raise ToolError("invalid_arguments", str(error),
                                retryable=False,
                                action="fix_arguments") from error
        raise ToolError("invalid_arguments", f"unknown control tool: {name}",
                        retryable=False, action="fix_arguments")

    def _lifecycle(self, name: str, arguments: Mapping[str, Any],
                   client: str | None = None,
                   workspace: str | None = None) -> dict[str, Any]:
        if name == "connect_seat":
            return self._connect_seat(arguments, client, workspace)
        return self._match_lifecycle(name, arguments, client)


    def _current_config(self) -> dict[str, Any]:
        """The saved run config as written, including an ``instances`` list.

        ``load_config`` insists on a single ``target_dir``; a match file has
        neither that nor a runnable instance, so it is read directly.
        """
        from ra2yr_agent.runtime import default_config_path

        path = self._config_path if self._config_path is not None else default_config_path()
        try:
            data = json.loads(Path(path).read_text())
        except OSError as error:
            raise GameProcessError(f"cannot read game config {path}: {error}") from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise GameProcessError(f"invalid game config {path}: {error}") from error
        if not isinstance(data, dict):
            raise GameProcessError(f"game config must be a JSON object: {path}")
        return data

    def _register_match(self) -> dict[str, Any]:
        """Register the seats the saved configuration describes; no keys are returned."""
        from ra2yr_agent.runtime.instance import (agent_count, agent_udp_ports,
                                                  match_instances, seat_names)

        config = self._current_config()
        instances = match_instances(config)
        agents = agent_count(config)
        # Only an explicit directory list claims to cover every seat; a single
        # target_dir is one seat of the match, and a pool derives the count.
        if "instances" in config and len(instances) != agents:
            raise GameProcessError(
                f"目录有 {len(instances)} 个，但席位表有 {agents} 个 agent；两者必须一一对应")
        # A standalone directory is one seat of the match: its identity comes
        # from the declared seat, not from its position in the list.
        names = seat_names(config)
        udp_ports = agent_udp_ports(config)
        for item in instances:
            seat = item["seat"]
            self._check_instance(item, agents, names,
                                 udp_port=udp_ports[seat] if seat < len(udp_ports) else None)
        directories = [item["target_dir"] for item in instances]
        match = self._registry.current(directories)
        changed = False
        keys_rotated = False
        if match is not None:
            was_running = match.running
            running = self._registry.has_running_instances(match)
            if running:
                change = self._registry.reconcile(match, apply=False)
                if change.changed:
                    raise GameProcessError(
                        "prepared directories changed while the match is running; "
                        "stop_match first")
            elif was_running:
                # A stopped match is retired; re-registering starts a fresh one
                # so keys cannot be reused across two match runs.
                self._drop_game_python_for_match(match)
                self._timelines.end_match(match.id, "match_retired")
                self._registry.retire(match)
                match = None
            else:
                change = self._registry.reconcile(match)
                if change.configuration:
                    self._drop_game_python_for_match(match)
                    self._timelines.end_match(match.id, "match_retired")
                    self._registry.retire(match)
                    match = None
                    changed = True
                else:
                    changed = change.changed
        if match is None:
            # Directories are reusable only after every process in the previous
            # match has stopped; a changed slot list must not detach live seats.
            for other in list(self._registry.matches()):
                if any(str(seat.target) in directories for seat in other.seats):
                    if self._registry.has_running_instances(other):
                        raise GameProcessError(
                            f"目录仍属于运行中的对局 {other.id}；先结束整场对局再复用")
                    self._drop_game_python_for_match(other)
                    self._timelines.end_match(other.id, "match_retired")
                    self._registry.retire(other)
            try:
                match = self._registry.create(directories,
                                              name=str(config.get("name", "")))
            except ValueError as error:
                raise GameProcessError(
                    f"{error}；先准备这些目录再取对局配置") from error
            keys_rotated = True
            changed = True
        seats = [{"seat_index": seat.index,
                  "seat_id": getattr(seat.manager, "seat_id", None),
                  "name": seat.name,
                  "directory": str(seat.target),
                  "port": seat.port,
                  "bound": seat.binding.holder is not None}
                 for seat in match.seats]
        return {"match_id": match.id, "name": match.name,
                "changed": changed, "keys_rotated": keys_rotated, "seats": seats}

    @staticmethod
    def _agent_names(config: Mapping[str, Any]) -> list[str]:
        spawn = config.get("spawn")
        players = spawn.get("players") if isinstance(spawn, dict) else None
        if not isinstance(players, list):
            return []
        return [str(entry.get("name") or "") for entry in players
                if isinstance(entry, dict) and entry.get("type", "computer") == "agent"]

    @staticmethod
    def _check_instance(item: Mapping[str, Any], total: int, names: list[str], *,
                        udp_port: int | None = None) -> None:
        """Refuse a directory that was prepared for a different match."""
        from ra2yr_agent.mcp.matches import read_instance

        directory = Path(item["target_dir"])
        try:
            described = read_instance(directory)
        except ValueError as error:
            raise GameProcessError(f"{directory} 尚未准备：{error}") from error
        if described["seat"] != item["seat"]:
            raise GameProcessError(
                f"{directory} 记录的是 {described['seat']} 号席位，本局应为 {item['seat']} 号；请重新准备")
        if described["port"] != item["port"]:
            raise GameProcessError(
                f"{directory} 记录服务端口 {described['port']}，本局应为 {item['port']}；请重新准备")
        # The process probe reads its port from ra2yrcpp.json while the tools
        # connect with instance.json; both must name the same service.
        try:
            probe = json.loads((directory / "ra2yrcpp.json").read_text())
        except (OSError, UnicodeError, json.JSONDecodeError):
            probe = None
        if not isinstance(probe, dict):
            raise GameProcessError(f"{directory} 缺少可读的 ra2yrcpp.json；请重新准备")
        probe_port = probe.get("port")
        if isinstance(probe_port, bool) or not isinstance(probe_port, int):
            raise GameProcessError(f"{directory} 的 ra2yrcpp.json 没有有效服务端口；请重新准备")
        if probe_port != item["port"]:
            raise GameProcessError(
                f"{directory} 的 ra2yrcpp.json 服务端口 {probe_port} 与记录不一致；请重新准备")
        if udp_port is not None:
            if described["udp_port"] is None:
                raise GameProcessError(f"{directory} 的记录缺少 UDP 端口；请重新准备")
            if described["udp_port"] != udp_port:
                raise GameProcessError(
                    f"{directory} 记录 UDP 端口 {described['udp_port']}，本局应为 {udp_port}；请重新准备")
        recorded = described.get("seats") or []
        recorded_total = described.get("player_count")
        if not isinstance(recorded_total, int) or isinstance(recorded_total, bool):
            recorded_total = len(recorded)
        if recorded_total != total or len(recorded) != total:
            raise GameProcessError(
                f"{directory} 记录对局有 {recorded_total} 个席位，本局为 {total} 个；请重新准备")
        expected_name = names[item["seat"]] if item["seat"] < len(names) else ""
        if expected_name and described["name"] != expected_name:
            raise GameProcessError(f"{directory} 的席位名与当前配置不一致；请重新准备")
        if names and recorded[:len(names)] != names:
            raise GameProcessError(f"{directory} 记录的席位名单与当前配置不一致；请重新准备")

    def _match_lifecycle(self, name: str, arguments: Mapping[str, Any],
                         client: str | None) -> dict[str, Any]:
        if self._registry is None:
            raise GameProcessError("no match registry is available in this process")
        if name == "list_matches":
            return {"matches": self._registry.list_status()}
        if name == "register_match":
            return self._register_match()
        if name == "get_seat_keys":
            return self._seat_keys(self._match_for(arguments.get("match")))
        match_id = arguments.get("match")
        if not isinstance(match_id, str) or not match_id:
            matches = self._registry.matches()
            if len(matches) != 1:
                raise ValueError("match is required when no single match is registered")
            match_id = matches[0].id
        if name == "start_match":
            return self._registry.start(match_id)
        if name == "stop_match":
            force = arguments.get("force", False)
            if not isinstance(force, bool):
                raise ValueError("force must be a boolean")
            match = self._registry.get(match_id)
            self._drop_game_python_for_match(match)
            result = self._registry.stop(match_id, force=force)
            if not any(item is match for item in self._registry.matches()):
                self._timelines.end_match(match_id, "match_stopped")
            return result
        raise GameProcessError(f"unknown lifecycle tool: {name}")

    def _match_for(self, match_id: Any):
        if match_id is None:
            matches = self._registry.matches()
            if len(matches) != 1:
                raise ValueError("match is required when no single match is registered")
            return matches[0]
        if not isinstance(match_id, str) or not match_id:
            raise ValueError("match must be a nonempty string")
        return self._registry.get(match_id)

    @staticmethod
    def _seat_keys(match: Any) -> dict[str, Any]:
        seats = []
        for seat in match.seats:
            seats.append({
                "seat_index": seat.index,
                "seat_id": getattr(seat.manager, "seat_id", None),
                "name": seat.name,
                "port": seat.port,
                "bound": seat.binding.holder is not None,
                "holder": seat.binding.holder,
                "key": match.key_of(seat),
            })
        return {"match_id": match.id, "seats": seats}

    def _connect_seat(self, arguments: Mapping[str, Any], client: str | None,
                      workspace: str | None = None) -> dict[str, Any]:
        """Bind the caller to the seat its key opens; the key itself is not returned."""
        if self._registry is None:
            raise GameProcessError("no match is registered; a seat key cannot be used yet")
        if client is None:
            raise GameProcessError("the caller identity is missing; connect_seat needs it")
        # Validate the workspace before claiming the seat, so a bad path does
        # not leave the caller bound and the entry file silently skipped.
        session_workspace = self._session_workspace(workspace)
        seat, _fresh, previous = self._registry.claim(arguments["key"], client)
        self._timelines.end_client(client, "rebound")
        self._timelines.end_seat(
            seat, "seat_taken_over" if previous is not None else "rebound")
        if previous is not None:
            self._drop_game_python(previous)
        # Reclaiming a seat must not reuse the old seat's interpreter state.
        self._drop_game_python(client)
        try:
            self._timelines.start_capture(
                workspace=session_workspace, seat=seat, client=client,
                match_id=self._registry.match_of(seat))
        except Exception as error:  # noqa: BLE001 - binding must still succeed
            logging.getLogger(__name__).exception(
                "could not start the event timeline: %s", error)
        identity = self._start_seat_stream(seat)
        entry = self._run_connect_entry(client, session_workspace)
        return {"match_id": self._registry.match_of(seat),
                "seat_id": getattr(seat.manager, "seat_id", None),
                "seat_index": seat.index,
                "house_id": identity.get("house_id") if identity else None,
                "country": identity.get("country") if identity else None,
                "identity_note": None if identity else "game has not reached in_game yet",
                "on_connect_seat": entry}

    def _run_connect_entry(self, client: str | None,
                           session_workspace: Path | None) -> dict[str, Any]:
        """Run the session's on_connect_seat.py in its seat worker when present."""
        from ra2yr_agent.workspace import (ON_CONNECT_SEAT_FILE,
                                           ON_CONNECT_SEAT_TIMEOUT_S)
        # Do not create a runner (or touch the seat's port) just to look for
        # the file: connect_seat still drops the old runner when there is none.
        if not (self._runner_workspace(client, session_workspace)
                / ON_CONNECT_SEAT_FILE).is_file():
            return {"ran": False}
        with self._seat_lock(client):
            runner = self._runner_for(client, session_workspace)
            path = Path(runner.workspace) / ON_CONNECT_SEAT_FILE
            if not path.is_file():
                return {"ran": False}
            try:
                result = runner.run(code=None, file=ON_CONNECT_SEAT_FILE,
                                    timeout_s=ON_CONNECT_SEAT_TIMEOUT_S)
            except Exception as error:  # noqa: BLE001 - binding already succeeded
                logging.getLogger(__name__).exception(
                    "%s could not run", ON_CONNECT_SEAT_FILE)
                return {"ran": True, "status": "error",
                        "error": f"{type(error).__name__}: {error}"}
        status = result.get("status")
        entry: dict[str, Any] = {"ran": True, "status": status}
        if status != "ok":
            exception = result.get("exception")
            message = (exception.get("message")
                       if isinstance(exception, Mapping) else None)
            entry["error"] = str(message or status)
        return entry

    def _start_seat_stream(self, seat: Any) -> dict[str, Any] | None:
        """Start this seat's receiver once and report the identity the game has."""
        ready = self._seat_engine_ready(seat)
        try:
            port = self._registry.engine(seat)
            self._bind_timeline_events(port, seat)
            port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
            start = getattr(port, "start_events", None)
            if callable(start):
                start()
            seat.stream_started = True
            return self._seat_identity(port) if ready else None
        except Exception as exc:  # noqa: BLE001 - connecting must not depend on the game
            logging.getLogger(__name__).warning(
                "could not start the seat event stream: %s", exc)
            return None

    @staticmethod
    def _seat_identity(port: Any) -> dict[str, Any] | None:
        """The local player's house and country, or None before in_game."""
        try:
            state = port.get_player_state()
        except Exception:  # noqa: BLE001 - no game yet is a normal answer
            return None
        player = state.get("player") if isinstance(state, Mapping) else None
        if not isinstance(player, Mapping):
            return None
        return {"house_id": player.get("house_id"), "country": player.get("country_id")}

    def _dispatch_message(self, message: Mapping[str, Any]) -> None:
        try:
            response = self.handle(message)
        except Exception:  # noqa: BLE001 - one request must not close the stream
            logging.getLogger(__name__).exception("unhandled request error")
            response = self._error(None, -32603, "internal error")
        if response is not None:
            self._write(response)

    def _answer(self, line: str) -> dict[str, Any] | None:
        """Decode and dispatch one input line."""
        if len(line) > MAX_LINE_LENGTH:
            return self._error(None, -32700, "Message too large")
        try:
            message = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._error(None, -32700, "Parse error")
        return self.handle(message)

    def run(self, input_stream: TextIO | None = None, output_stream: TextIO | None = None) -> None:
        source = input_stream or sys.stdin
        sink = output_stream or sys.stdout
        with self._output_lock:
            self._output = sink
        try:
            for line in source:
                # Long tools run off the read loop; seats keep independent
                # workers and only same-seat calls share a lock.
                try:
                    message = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    self._write(self._answer(line))
                    continue
                params = message.get("params") if isinstance(message, Mapping) else None
                is_tool_call = (isinstance(message, Mapping)
                                and message.get("method") == "tools/call"
                                and isinstance(params, Mapping))
                if is_tool_call:
                    name = params.get("name")
                    if isinstance(name, str) and name in self._catalog.lifecycle:
                        self._router.submit_global(self._dispatch_message, message)
                    else:
                        self._router.submit(self._client(params),
                                            self._dispatch_message, message)
                else:
                    answer = self._answer(line)
                    if answer is not None:
                        self._write(answer)
        finally:
            close = getattr(self._engine_port, "close", None)
            try:
                if callable(close):
                    close()
            finally:
                self.close()
                close_registry = getattr(self._registry, "close", None)
                if callable(close_registry):
                    close_registry()
                with self._output_lock:
                    self._output = None


def _is_match_document(document: dict) -> bool:
    """Whether a configuration describes a match instead of one directory."""
    root = document.get("instances_root")
    if isinstance(root, str) and root:
        return True
    instances = document.get("instances")
    return isinstance(instances, list) and bool(instances)


def server_for_config(config_path=None) -> MCPServer:
    """A server that always has a match registry.

    The registry exists even when no game is prepared, so match tools stay
    available; the configured instance, when it describes itself, is registered
    as one extra seat.
    """
    from ra2yr_agent.mcp.matches import INSTANCE_NAME, MatchRegistry

    registry = MatchRegistry()
    if config_path is not None:
        try:
            saved = json.loads(Path(config_path).read_text())
        except (OSError, UnicodeError, json.JSONDecodeError):
            saved = None
        if isinstance(saved, dict) and _is_match_document(saved):
            # A match file names every seat; register_match registers them
            # on demand so a directory that is not prepared yet cannot fail the
            # whole server at start-up.
            return MCPServer(registry=registry, config_path=config_path)
        try:
            from ra2yr_agent.runtime import load_config, target_directory

            target, _ = target_directory(load_config(config_path))
        except Exception as error:  # a missing game must not stop MCP
            logging.getLogger(__name__).warning(
                "no game instance is registered at start-up: %s", error)
        else:
            if (target / INSTANCE_NAME).is_file():
                try:
                    registry.create([target])
                except Exception as error:  # keep serving without it
                    logging.getLogger(__name__).warning(
                        "registered instance rejected: %s", error)
    return MCPServer(registry=registry, config_path=config_path)


def main(config_path=None) -> None:
    """Serve the stdio stream until the client closes it or the user stops us.

    Ctrl+C in a foreground run and a client that disappeared mid-reply are both
    ordinary shutdowns, not failures; the run loop still closes the engine port
    and the catalog on its way out.
    """
    try:
        if config_path is None:
            from ra2yr_agent.runtime import default_config_path

            default = default_config_path()
            config_path = default if Path(default).is_file() else None
        # stdout is the JSON-RPC channel. Anything else that prints — a stray
        # library message, a diagnostic — must land on stderr instead of
        # corrupting a frame the client is parsing.
        protocol = sys.stdout
        sys.stdout = sys.stderr
        server_for_config(config_path).run(sys.stdin, protocol)
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:
        # The parent stopped reading; there is nowhere left to report this.
        pass
    except Exception:  # noqa: BLE001 - a crash must leave a trace for the operator
        logging.getLogger(__name__).exception("MCP server stopped on an unexpected error")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
