"""Small stdio MCP server exposing observations, player commands and process lifecycle."""

from __future__ import annotations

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
from ra2yr_agent.mcp.presentation import readable_value
from ra2yr_agent.prompts import mcp_instructions
from ra2yr_agent.runtime import GameProcessError


SUPPORTED_PROTOCOL_VERSIONS = frozenset(
    {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
)
MAX_LINE_LENGTH = 1_048_576


#: Request metadata key carrying the calling session, set by the client plugin.
CLIENT_META = "ra2yr/client"


class MCPServer:
    def __init__(self, engine_port: Any | None = None, game_manager: Any | None = None,
                 output: TextIO | None = None,
                 catalog: ToolCatalog | None = None,
                 registry: Any | None = None,
                 config_path: Any | None = None) -> None:
        self._engine_port = engine_port
        self._registry = registry
        self._config_path = config_path
        self._game_manager = game_manager or self._registry_manager()
        self._output = output
        self._catalog = catalog or build_catalog()
        self._instructions = mcp_instructions()
        self._events_attached = False
        self._output_lock = RLock()

    def _games(self) -> Any:
        if self._game_manager is None:
            from ra2yr_agent.runtime import GameProcessManager

            self._game_manager = GameProcessManager(self._config_path)
        return self._game_manager

    def _registry_manager(self) -> Any | None:
        """The manager of the only seat, so lifecycle tools need no config."""
        if self._registry is None:
            return None
        seats = self._registry.seats()
        return seats[0].manager if len(seats) == 1 else None

    def _legacy_manager(self, client: str | None = None) -> Any:
        """The process manager the single-instance tools operate on.

        A match may hold several seats and no single ``target_dir``, so those
        tools cannot pick one implicitly; they say so instead of failing deep
        inside the configuration loader.
        """
        manager = self._registry_manager()
        if manager is not None:
            return manager
        if self._registry is not None:
            seats = self._registry.seats()
            if not seats:
                if client is not None and self._registry.host == client:
                    raise GameProcessError(
                        "尚未注册任何席位；先调用 get_current_match 注册当前配置")
                raise GameProcessError(
                    "当前 MCP 还没有对局；等待主持会话注册配置并分配席位钥匙，"
                    "再用 connect_seat 接管")
            raise GameProcessError(
                f"这场对局有 {len(seats)} 个席位，单实例工具"
                "（start_game/stop_game/get_game_status/connect_game）不适用；"
                "查看状态用 list_matches，控制进程用 start_match/stop_match")
        return self._games()

    @staticmethod
    def _client(params: Mapping[str, Any]) -> str | None:
        """The calling session, carried out of band so models cannot set it."""
        meta = params.get("_meta")
        if not isinstance(meta, Mapping):
            return None
        value = meta.get(CLIENT_META)
        return value if isinstance(value, str) and value else None

    def _notify_seat(self, seat: Any, envelope: dict[str, Any]) -> None:
        """Deliver one seat's notice to its current holder before lifecycle cleanup."""
        match_id = self._registry.match_of(seat) if self._registry is not None else ""
        holder = seat.binding.holder
        if holder is not None:
            self._notify({**envelope, "target": holder, "epoch": seat.binding.epoch,
                          "match": match_id})
        if envelope.get("notice") == "match_ended" and self._registry is not None:
            self._registry.mark_ended(seat)

    def _seat_port(self, client: str | None) -> Any:
        seats = self._registry.seats()
        if not seats:
            if client is not None and self._registry.host == client:
                raise GameProcessError(
                    "尚未注册任何席位；先调用 get_current_match 注册当前配置")
            raise GameProcessError(
                "当前 MCP 还没有对局；等待主持会话注册配置并分配席位钥匙，"
                "再用 connect_seat 接管")
        if client is None:
            raise GameProcessError("the caller identity is missing; connect_seat needs it")
        seat = self._registry.seat_of(client)
        if seat is None:
            raise GameProcessError(
                "this session does not control a seat; "
                "call connect_seat with a seat key first")
        match_id = self._registry.match_of(seat)
        match = self._registry.get(match_id)
        if seat.index in match.ended_seats:
            raise GameProcessError(
                "本席位所在对局已结束；等待主持或用户重开，可用 list_matches 查看状态")
        port = self._registry.engine(seat)
        port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
        self._catalog.install(port)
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
            # Actions own the decision to notify; the catalog only wires them.
            self._catalog.install(self._engine_port)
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
        schema = definition["inputSchema"]
        unknown = set(arguments) - schema.get("properties", {}).keys()
        if unknown and schema.get("additionalProperties", True) is False:
            return self._tool_error("unsupported argument(s): " + ", ".join(sorted(unknown)))
        missing = set(definition["inputSchema"].get("required", ())) - arguments.keys()
        if missing:
            return self._tool_error("missing argument(s): " + ", ".join(sorted(missing)))
        client = self._client(params)
        if action is None:
            try:
                value = self._lifecycle(name, arguments, client)
            except (ValueError, GameProcessError, RA2YRCppError) as exc:
                return self._tool_error(str(exc))
            except Exception as error:  # noqa: BLE001 - keep the stream alive
                logging.getLogger(__name__).exception("game process operation failed")
                return self._tool_error(f"game process operation failed: {type(error).__name__}")
        else:
            try:
                if action.validate is not None:
                    action.validate(arguments)
                value = readable_value(action.invoke(self._port(client), arguments))
            except (ValueError, GameProcessError, RA2YRCppError) as exc:
                return self._tool_error(str(exc))
            except Exception:
                return self._tool_error("game operation failed")
        return {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}],
            "structuredContent": value,
            "isError": False,
        }

    #: Operations only the host session may start.
    HOST_ONLY = frozenset({"get_current_match", "start_match", "stop_match",
                           "rotate_seat", "start_game", "stop_game", "connect_game"})

    def _require_host(self, client: str | None) -> None:
        if client is None and self._registry is not None and self._registry.matches():
            raise GameProcessError(
                "生命周期工具需要调用方身份；本进程已有对局，无法把匿名调用当作主持")
        """Lifecycle changes belong to the host; the first caller becomes it."""
        if self._registry is None or client is None:
            return
        self._registry.claim_host(client)

    def _lifecycle(self, name: str, arguments: Mapping[str, Any],
                   client: str | None = None) -> dict[str, Any]:
        if name == "connect_seat":
            return self._connect_seat(arguments, client)
        if name == "release_host":
            return self._release_host(client)
        if name in ("get_current_match", "start_match", "stop_match", "rotate_seat",
                    "list_matches"):
            return self._match_lifecycle(name, arguments, client)
        if name in self.HOST_ONLY:
            self._require_host(client)
        manager = self._legacy_manager(client)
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
            return {**status, "connection": self._port(client).attach_game()}
        game_id = arguments.get("game_id")
        if not isinstance(game_id, str) or not game_id:
            raise ValueError("game_id is required")
        force = arguments.get("force", False)
        if not isinstance(force, bool):
            raise ValueError("force must be a boolean")
        return manager.stop(game_id, force=force)

    def _release_host(self, client: str | None) -> dict[str, Any]:
        """Let the host step down, so a new session can take the role."""
        if self._registry is None or self._registry.host is None:
            return {"released": False, "host": None}
        if client is None or self._registry.host != client:
            raise GameProcessError("only the host session may release the host role")
        self._registry.release_host()
        return {"released": True, "host": None}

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

    def _current_match(self) -> dict[str, Any]:
        """The match the saved configuration describes, with its seat keys.

        Keys are only returned for seats that were never claimed: a claim
        retires the key it used, and re-issuing one is what rotate_seat is for.
        """
        from ra2yr_agent.runtime.instance import (agent_count, agent_udp_ports,
                                                  match_instances)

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
        from ra2yr_agent.runtime.instance import seat_names

        names = seat_names(config)
        udp_ports = agent_udp_ports(config)
        spawn = config.get("spawn")
        players = spawn.get("players") if isinstance(spawn, dict) else None
        from ra2yr_agent.runtime.instance import spawn_declaration
        for item in instances:
            seat = item["seat"]
            self._check_instance(item, agents, names,
                                 udp_port=udp_ports[seat] if seat < len(udp_ports) else None)
        directories = [item["target_dir"] for item in instances]
        match = self._registry.current(directories)
        if match is not None:
            was_running = match.running
            running = self._registry.has_running_instances(match)
            if was_running and not running:
                self._registry.retire(match)
                match = None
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
        else:
            # The directories may have been prepared again since registration.
            self._registry.refresh(match)
        seats = []
        for seat in match.seats:
            key = match.key_of(seat)
            available = seat.binding.epoch == 0 and seat.binding.holder is None and bool(key)
            seats.append({"seat": seat.index, "name": seat.name,
                          "directory": str(seat.target), "port": seat.port,
                          "bound": seat.binding.holder is not None,
                          "key": key if available else None,
                          "spawn": spawn_declaration(seat.target, seat.index, players),
                          "prompt": None if not available
                          else self._seat_prompt(seat.name, seat.index, key)})
        return {"match": match.id, "name": match.name, "seats": seats,
                "hint": "已被认领的席位不再返回钥匙；换发请用 rotate_seat"}

    @staticmethod
    def _agent_names(config: Mapping[str, Any]) -> list[str]:
        spawn = config.get("spawn")
        players = spawn.get("players") if isinstance(spawn, dict) else None
        if not isinstance(players, list):
            return []
        return [str(entry.get("name") or "") for entry in players
                if isinstance(entry, dict) and entry.get("type", "computer") == "agent"]

    @staticmethod
    def _seat_prompt(name: str, index: int, key: str) -> str:
        return (f"你是本轮对局的 {name}（{index} 号席位）。先用 connect_seat 接管这把钥匙：{key}。"
                "接管成功后调用 get_game_info 与 get_player_state，确认自己的身份与当前帧号；"
                "如果 stage 不是 in_game，等待并重复观测，不要据此判断玩家或单位状态。")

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
            return {"matches": [{"match": match.id, "name": match.name,
                                 "seats": [seat.to_dict() for seat in match.seats]}
                                for match in self._registry.matches()]}
        self._require_host(client)
        if name == "get_current_match":
            return self._current_match()
        match_id = arguments["match"]
        if name == "start_match":
            return self._registry.start(match_id)
        if name == "stop_match":
            force = arguments.get("force", False)
            if not isinstance(force, bool):
                raise ValueError("force must be a boolean")
            return self._registry.stop(match_id, force=force)
        seat_index = arguments["seat"]
        seat = next((seat for seat in self._registry.get(match_id).seats
                     if seat.index == seat_index), None)
        if seat is None:
            raise ValueError(f"match {match_id} has no seat {seat_index}")
        return {"match": match_id, "seat": seat.index,
                "key": self._registry.issue_key(seat)}

    def _connect_seat(self, arguments: Mapping[str, Any], client: str | None) -> dict[str, Any]:
        """Bind the caller to the seat its key opens, returning a fresh key."""
        if self._registry is None:
            raise GameProcessError("no match is registered; a seat key cannot be used yet")
        if client is None:
            raise GameProcessError("the caller identity is missing; connect_seat needs it")
        seat, key, displaced = self._registry.claim(arguments["key"], client)
        if displaced is not None:
            # The previous holder learns that it lost the seat instead of
            # discovering it from a failed tool call later.
            self._notify({"notice": "seat_lost", "urgent": True,
                          "data": {"seat": seat.index, "name": seat.name,
                                   "reason": "taken over"},
                          "target": displaced, "epoch": seat.binding.epoch,
                          "match": self._registry.match_of(seat)})
        identity = self._start_seat_stream(seat)
        return {"seat": seat.index, "name": seat.name, "match": self._registry.match_of(seat),
                "key": key, "epoch": seat.binding.epoch, "displaced": displaced,
                "directory": str(seat.target), "port": seat.port,
                "house_id": identity.get("house_id") if identity else None,
                "country": identity.get("country") if identity else None,
                "identity_note": None if identity else "game has not reached in_game yet"}

    def _start_seat_stream(self, seat: Any) -> dict[str, Any] | None:
        """Start this seat's receiver once and report the identity the game has."""
        try:
            port = self._registry.engine(seat)
            port.set_notice_sink(lambda envelope, seat=seat: self._notify_seat(seat, envelope))
            self._catalog.install(port)
            start = getattr(port, "start_events", None)
            if callable(start):
                start()
            seat.stream_started = True
            return self._seat_identity(port)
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
                # A protocol server outlives any single request: one bad line
                # must not take the whole session, and therefore every tool,
                # down with it.
                try:
                    response = self._answer(line)
                except Exception:  # noqa: BLE001 - the stream stays open
                    logging.getLogger(__name__).exception("unhandled request error")
                    response = self._error(None, -32603, "internal error")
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
            # A match file names every seat; get_current_match registers them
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
