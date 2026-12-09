"""Small stdio MCP server exposing observations, player commands and process lifecycle."""

from __future__ import annotations

import concurrent.futures
import json
import logging
import shutil
import sys
import time
import uuid

from ra2yr_agent.observability import record, trace_context
from pathlib import Path
from threading import RLock
from collections.abc import Mapping
from typing import Any, TextIO

from ra2yr_agent.actions.runtime import ActionRuntime, Trigger
from ra2yr_agent.engine.ra2yrcpp.client import RA2YRCppError
from ra2yr_agent.engine_port.errors import ActionError
from ra2yr_agent.mcp.catalog import ToolCatalog, build_catalog
from ra2yr_agent.mcp.events import EventHub
from ra2yr_agent.mcp.errors import (ToolError, game_disconnected, match_ended,
                                   seat_key_invalid, seat_not_bound, seat_taken_over,
                                   seat_unknown)
from ra2yr_agent.mcp.matches import MatchError
from ra2yr_agent.mcp.router import SessionRouter
from ra2yr_agent.mcp.presentation import readable_value
from ra2yr_agent.prompts import mcp_instructions
from ra2yr_agent.runtime import GameProcessError


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576


#: Request metadata key carrying the calling session, set by the client plugin.
CLIENT_META = "ra2yr/client"

#: Request metadata key naming the session workspace `game_python` may use.
WORKSPACE_META = "ra2yr/workspace"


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
        self._runtimes: dict[int, ActionRuntime] = {}
        self._runtime_lock = RLock()
        self._seat_locks: dict[str, RLock] = {}
        self._seat_locks_guard = RLock()
        self._game_runners: dict[str, Any] = {}
        self._game_runners_guard = RLock()
        self._events = EventHub(self._notify_client)
        self._event_ports: set[int] = set()
        self._event_clients: dict[int, str] = {}
        self._router = SessionRouter(name="ra2yr")
        self.action_timeout = 300.0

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

        port.subscribe_events(handle)
        self._event_ports.add(key)

    def _notify_seat(self, seat: Any, envelope: dict[str, Any]) -> None:
        """Deliver one seat's notice to its current holder before lifecycle cleanup."""
        match_id = self._registry.match_of(seat) if self._registry is not None else ""
        holder = seat.binding.holder
        if holder is not None:
            self._notify({**envelope, "target": holder, "match": match_id})
        if envelope.get("notice") == "match_ended" and self._registry is not None:
            self._registry.mark_ended(seat)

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
            raise seat_unknown(
                "当前 MCP 还没有对局；先调用 register_match 注册配置，再用 connect_seat 接管")
        if client is None:
            raise seat_not_bound("the caller identity is missing; connect_seat needs it")
        seat = self._registry.seat_of(client)
        if seat is None:
            displaced = self._registry.displaced(client)
            if displaced is not None:
                raise seat_taken_over(
                    "你的席位已被接管，密钥已换发。不要重试；向主持报告并停止该席位的操作。",
                    match_id=displaced.get("match_id"),
                    seat_id=displaced.get("seat_id"),
                    seat_index=displaced.get("seat_index"))
            raise seat_not_bound("当前会话还没有绑定席位；先调用 connect_seat。")
        match_id = self._registry.match_of(seat)
        match = self._registry.get(match_id)
        if seat.index in match.ended_seats:
            self._close_runtime_for(seat)
            raise match_ended(
                "本席位所在对局已结束；等待主持或用户重开，可用 list_matches 查看状态",
                match_id=match_id, seat_id=getattr(seat.manager, "seat_id", None),
                seat_index=seat.index)
        return seat

    @staticmethod
    def _seat_engine_ready(seat: Any) -> bool:
        """Whether the MCP process record says the game reached its service port."""
        try:
            status = seat.manager.status()
        except Exception:  # noqa: BLE001 - an unreadable process is simply not ready
            return False
        game = status.get("game") if isinstance(status, Mapping) else None
        return (isinstance(status, Mapping) and status.get("state") == "running"
                and isinstance(game, Mapping) and bool(game.get("engine_ready")))

    def _require_game_for_action(self, client: str | None) -> None:
        """Stop gameplay Actions before they touch a non-running engine."""
        seat = self._bound_seat(client)
        if seat is None or self._seat_engine_ready(seat):
            return
        # Keep the error on the same structured surface as ActionError: the
        # model should wait/start the match, not treat a stopped game as a
        # disconnected transport or retry the shortcut.
        raise ToolError(
            "not_in_game",
            "this seat has no game in a match yet; start the match and wait for in_game "
            "before calling gameplay Actions",
            retryable=True, action="start_match", **self._seat_context(client))

    def _seat_port(self, client: str | None) -> Any:
        seat = self._bound_seat(client)
        if seat is None:
            raise seat_unknown(
                "当前 MCP 还没有对局；先调用 register_match 注册配置，再用 connect_seat 接管")
        port = self._registry.engine(seat)
        self._bind_events(port, client)
        port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
        self._runtime_for(port)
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
            # Actions own the decision to notify; the runtime wires them.
            self._runtime_for(self._engine_port)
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
        """Write one Action or game-stream notice to the client stream."""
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
        action = self._catalog.action(name) if isinstance(name, str) else None
        lifecycle = isinstance(name, str) and name in self._catalog.lifecycle
        system = (isinstance(name, str) and
                  name in getattr(self._catalog, "system", frozenset()))
        if action is not None and not action.exposes_tool:
            return self._tool_error("unknown tool")
        if action is None and not lifecycle and not system:
            if name in self._catalog.disabled:
                return self._tool_error(f'tool "{name}" is disabled by configuration')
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
        if action is None:
            try:
                value = (self._game_python(arguments, client, workspace)
                         if system else self._lifecycle(name, arguments, client))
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
        else:
            port = runtime = future = None
            try:
                if action.validate is not None:
                    action.validate(arguments)
                if getattr(action, "requires_game", True):
                    self._require_game_for_action(client)
                port = self._port(client)
                runtime = self._runtime_for(port)
                if getattr(action, "background", False):
                    value = runtime.start(action.identity, dict(arguments), trigger="tool")
                else:
                    future = runtime.invoke(action, Trigger("tool", dict(arguments)))
                    value = readable_value(future.result(timeout=self.action_timeout))
                    # A stopped sync Action cannot be interrupted mid-thread; it
                    # finishes with no value, which must not look like success.
                    instance_id = getattr(future, "instance_id", None)
                    if instance_id is not None:
                        try:
                            stopped = runtime.get(instance_id)["state"] == "cancelled"
                        except KeyError:
                            stopped = False
                        if stopped:
                            raise ToolError(
                                "cancelled", "the action instance was stopped",
                                retryable=False, action="stop",
                                **self._seat_context(client))
            except TimeoutError:
                if future is not None and getattr(future, "instance_id", None) and runtime is not None:
                    runtime.stop(future.instance_id)
                return self._tool_error(f"action {name} did not finish within "
                                        f"{self.action_timeout:g}s")
            except concurrent.futures.CancelledError:
                return self._tool_error(ToolError(
                    "cancelled", "the action instance was stopped", retryable=False,
                    action="stop", **self._seat_context(client)))
            except ToolError as exc:
                return self._tool_error(exc)
            except RA2YRCppError as exc:
                if isinstance(exc.__cause__, OSError):
                    if port is not None:
                        self._cancel_runtime_for_port(port)
                    return self._tool_error(
                        game_disconnected(str(exc), **self._seat_context(client)))
                return self._tool_error(ToolError(
                    "command_failed", str(exc), retryable=False, action="stop",
                    **self._seat_context(client)))
            except ActionError as exc:
                return self._tool_error(ToolError(
                    exc.code, str(exc), retryable=exc.retryable, action=exc.action,
                    **self._seat_context(client)))
            except GameProcessError as exc:
                return self._tool_error(str(exc))
            except ValueError as exc:
                return self._tool_error(ToolError(
                    "invalid_arguments", str(exc), retryable=False,
                    action="fix_arguments", **self._seat_context(client)))
            except Exception:
                return self._tool_error("game operation failed")
        failed = isinstance(value, Mapping) and value.get("status") in {"error", "timeout"}
        result = {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}],
            "isError": failed,
        }
        # structuredContent is a record in the MCP schema; a list or scalar would
        # make strict clients reject the whole result.
        if isinstance(value, Mapping):
            result["structuredContent"] = value
        return result

    def _runtime_for(self, port: Any) -> ActionRuntime:
        runtime = getattr(port, "action_runtime", None)
        if runtime is not None and not runtime._closed:
            return runtime
        key = id(port)
        with self._runtime_lock:
            runtime = getattr(port, "action_runtime", None)
            if runtime is not None and not runtime._closed:
                return runtime
            runtime = ActionRuntime(port, self._catalog.actions.values())
            runtime.launch()
            attach = getattr(port, "attach_action_host", None)
            if callable(attach):
                attach(runtime)
            try:
                port.action_runtime = runtime
            except (AttributeError, TypeError):
                pass
            self._runtimes[key] = runtime
            return runtime

    def _drop_runtime(self, port: Any) -> None:
        """Detach and stop one port's loop; id(port) reuse cannot revive it."""
        with self._runtime_lock:
            runtime = getattr(port, "action_runtime", None)
            if runtime is None:
                runtime = self._runtimes.pop(id(port), None)
            else:
                self._runtimes.pop(id(port), None)
            try:
                port.action_runtime = None
            except (AttributeError, TypeError):
                pass
        detach = getattr(port, "attach_action_host", None)
        if callable(detach):
            detach(None)
        if runtime is not None:
            runtime.close()

    def _cancel_runtime_for_port(self, port: Any) -> None:
        """Stop this seat's loop after a transport failure; the next call recreates it."""
        self._drop_runtime(port)

    def _close_runtime_for(self, seat: Any) -> None:
        """Stop the previous holder's loop before a takeover or after a match ends."""
        port = getattr(seat, "engine", None)
        if port is not None:
            self._drop_runtime(port)

    def _close_runtimes(self) -> None:
        with self._runtime_lock:
            runtimes, self._runtimes = list(self._runtimes.values()), {}
        for runtime in runtimes:
            port = getattr(runtime, "port", None)
            detach = getattr(port, "attach_action_host", None)
            if callable(detach):
                detach(None)
            runtime.close()

    def close(self) -> None:
        """Stop action loops and event subscriptions; safe to call twice."""
        try:
            self._router.close()
        except Exception:
            pass
        with self._game_runners_guard:
            runners, self._game_runners = list(self._game_runners.values()), {}
        for _port, _workspace, runner in runners:
            runner.close()
        self._close_runtimes()
        self._catalog.close()

    def _reload_actions(self) -> dict[str, Any]:
        """Rebuild the catalog; running instances keep their old code."""
        catalog = build_catalog()
        with self._runtime_lock:
            runtimes = list(self._runtimes.values())
        for runtime in runtimes:
            runtime.replace_actions(catalog.actions.values())
        self._catalog = catalog
        self._write({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
        return {"reloaded": True, "source": catalog.source,
                "tools": [tool["name"] for tool in catalog.tools],
                "disabled": sorted(catalog.disabled)}

    def _sync_actions(self) -> dict[str, Any]:
        """Replace the learning tree's default Actions with the packaged ones."""
        from ra2yr_agent.actions.loader import (ACTIONS_DIR, DEFAULT_DIR, LEARNING_DIR,
                                                sync_defaults)
        from ra2yr_agent.paths import AgentHome

        home = AgentHome.from_env(required=False)
        if home is None:
            raise GameProcessError(
                "sync_actions needs RA2YR_AGENT_HOME; without a home the packaged "
                "defaults are used directly and there is nothing to sync")
        default = home.root / LEARNING_DIR / ACTIONS_DIR / DEFAULT_DIR
        seeded = not default.exists()
        backup = default.with_name(f".default-backup-{uuid.uuid4().hex}")
        if default.exists():
            default.rename(backup)
        try:
            path = sync_defaults(home)
            # The synced files are only visible after a catalog rebuild; do both so
            # a single host call makes the packaged defaults usable. If the new
            # default cannot be loaded, put the previous tree back.
            reloaded = self._reload_actions()
        except Exception:
            if default.exists():
                shutil.rmtree(default, ignore_errors=True)
            if backup.exists():
                backup.rename(default)
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return {"synced": str(path), "seeded": seeded, "reloaded": True,
                "tools": reloaded["tools"], "disabled": reloaded["disabled"]}

    def _drop_game_python(self, client: str | None) -> None:
        key = client or "<anonymous>"
        with self._game_runners_guard:
            entry = self._game_runners.pop(key, None)
        if entry is not None:
            entry[2].close()
        if hasattr(self, "_events"):
            self._events.clear(key)

    def _seat_lock(self, client: str | None) -> RLock:
        key = client or "<anonymous>"
        with self._seat_locks_guard:
            return self._seat_locks.setdefault(key, RLock())

    def _game_python(self, arguments: Mapping[str, Any],
                     client: str | None = None,
                     workspace: str | None = None) -> dict[str, Any]:
        """Execute model code in an isolated worker with read-only game access."""
        from ra2yr_agent.mcp.game_python import (GamePythonError,
                                                 GamePythonRunner,
                                                 workspace_for)
        from ra2yr_agent.paths import AgentHome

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
        session_workspace: Path | None = None
        if workspace is not None:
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
            session_workspace = candidate
        with self._seat_lock(client):
            port = self._port(client)
            home = AgentHome.from_env(required=False)
            root = home.root if home is not None else Path.home() / ".ra2yr-agent"
            seat = self._registry.seat_of(client) if self._registry is not None else None
            key = f"seat-{seat.index}" if seat is not None else "default"
            runner_workspace = session_workspace or workspace_for(root, key)
            timeout = arguments.get("timeout_s", 30)
            runner_key = client or "<anonymous>"
            with self._game_runners_guard:
                entry = self._game_runners.get(runner_key)
                if (entry is None or entry[0] is not port
                        or entry[1] != runner_workspace):
                    if entry is not None:
                        entry[2].close()
                    entry = (port, runner_workspace, GamePythonRunner(
                        port, runner_workspace,
                        events=self._events, client=client,
                        prepare_layout=session_workspace is None))
                    self._game_runners[runner_key] = entry
                runner = entry[2]
            try:
                return runner.run(
                    code=code, file=file, timeout_s=float(timeout),
                    reset=bool(arguments.get("reset", False)))
            except TimeoutError as error:
                raise ToolError("timeout", str(error), retryable=False,
                                action="stop", **self._seat_context(client)) from error
            except (ValueError, GamePythonError) as error:
                raise ToolError("invalid_arguments", str(error), retryable=False,
                                action="fix_arguments", **self._seat_context(client)) from error
    def _lifecycle(self, name: str, arguments: Mapping[str, Any],
                   client: str | None = None) -> dict[str, Any]:
        if name == "reload_actions":
            return self._reload_actions()
        if name == "sync_actions":
            return self._sync_actions()
        if name == "connect_seat":
            return self._connect_seat(arguments, client)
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
                self._registry.retire(match)
                match = None
            else:
                change = self._registry.reconcile(match)
                if change.configuration:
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
            for seat in self._registry.get(match_id).seats:
                self._close_runtime_for(seat)
            return self._registry.stop(match_id, force=force)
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

    def _connect_seat(self, arguments: Mapping[str, Any], client: str | None) -> dict[str, Any]:
        """Bind the caller to the seat its key opens; the key itself is not returned."""
        if self._registry is None:
            raise GameProcessError("no match is registered; a seat key cannot be used yet")
        if client is None:
            raise GameProcessError("the caller identity is missing; connect_seat needs it")
        seat, _fresh, previous = self._registry.claim(arguments["key"], client)
        if previous is not None:
            self._drop_game_python(previous)
            self._close_runtime_for(seat)
        # Reclaiming a seat must not reuse the old seat's interpreter state.
        self._drop_game_python(client)
        identity = self._start_seat_stream(seat)
        return {"match_id": self._registry.match_of(seat),
                "seat_id": getattr(seat.manager, "seat_id", None),
                "seat_index": seat.index,
                "house_id": identity.get("house_id") if identity else None,
                "country": identity.get("country") if identity else None,
                "identity_note": None if identity else "game has not reached in_game yet"}

    def _start_seat_stream(self, seat: Any) -> dict[str, Any] | None:
        """Start this seat's receiver once and report the identity the game has."""
        ready = self._seat_engine_ready(seat)
        try:
            port = self._registry.engine(seat)
            port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
            self._runtime_for(port)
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
