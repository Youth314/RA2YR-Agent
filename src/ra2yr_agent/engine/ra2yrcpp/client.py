"""One-request binary HTTP transport for RA2YRCpp's local service."""

from __future__ import annotations

import ipaddress
import math
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .protocol import ProtocolBootstrapError, load_protocol


MAX_RESPONSE_BYTES = 64 * 1024 * 1024
READ_ONLY_COMMAND_TYPES = frozenset(
    {
        "ra2yrproto.commands.GetSystemState",
        "ra2yrproto.commands.GetGameState",
        "ra2yrproto.commands.ListBuildable",
        "ra2yrproto.commands.ReadValue",
    }
)


class RA2YRCppError(RuntimeError):
    """Base error for connection, protocol, and remote command failures."""


class RA2YRCppClient:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 14521,
        timeout: float = 5.0,
    ) -> None:
        if not isinstance(host, str):
            raise ValueError("host must be a loopback address")
        if host == "localhost":
            host = "127.0.0.1"
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("RA2YRCpp connections must use a loopback IP address") from exc
        if not address.is_loopback or "%" in host:
            raise ValueError("RA2YRCpp connections must use a loopback IP address")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be an integer from 1 to 65535")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("timeout must be a finite positive number")
        self.host = host
        self.port = port
        url_host = f"[{host}]" if ":" in host else host
        self._url = f"http://{url_host}:{port}/"
        self._timeout = float(timeout)
        self._opener = build_opener(ProxyHandler({}))
        try:
            self._proto = load_protocol()
        except ProtocolBootstrapError as exc:
            raise RA2YRCppError(str(exc)) from exc

    def execute(self, command: object) -> object:
        """Send one blocking observation command and return its typed response."""
        descriptor = getattr(command, "DESCRIPTOR", None)
        command_name = getattr(descriptor, "full_name", None)
        if command_name not in READ_ONLY_COMMAND_TYPES:
            raise RA2YRCppError("only GetSystemState, GetGameState, and ReadValue are allowed")
        core = self._proto.core
        envelope = core.Command(
            command_type=core.CLIENT_COMMAND,
            blocking=True,
        )
        envelope.command.Pack(command)
        request = Request(
            self._url,
            data=envelope.SerializeToString(),
            headers={
                "Accept": "application/octet-stream",
                "Content-Type": "application/octet-stream",
            },
            method="POST",
        )

        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                if response.status != 200:
                    raise RA2YRCppError(
                        f"RA2YRCpp returned HTTP status {response.status}"
                    )
                length = response.headers.get("Content-Length")
                if length is not None and int(length) > MAX_RESPONSE_BYTES:
                    raise RA2YRCppError("RA2YRCpp response exceeds the size limit")
                payload = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise RA2YRCppError(f"RA2YRCpp returned HTTP status {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            # The usual cause is a game that is not running; say what to do
            # instead of surfacing a bare socket error to the model.
            raise RA2YRCppError(
                "游戏没有在运行。先调用 start_game 启动游戏，再用 connect_game 建立连接。"
                f"（{exc}）") from exc
        except ValueError as exc:
            raise RA2YRCppError(f"RA2YRCpp request failed: {exc}") from exc

        if len(payload) > MAX_RESPONSE_BYTES:
            raise RA2YRCppError("RA2YRCpp response exceeds the size limit")
        response = core.Response()
        try:
            response.ParseFromString(payload)
        except Exception as exc:
            raise RA2YRCppError("RA2YRCpp returned an invalid protobuf response") from exc

        if response.code != core.OK:
            message = core.TextResponse()
            if response.body.Unpack(message):
                raise RA2YRCppError(f"RA2YRCpp rejected command: {message.message}")
            raise RA2YRCppError("RA2YRCpp rejected command")

        poll = core.PollResults()
        if not response.body.Unpack(poll):
            raise RA2YRCppError("RA2YRCpp returned an unexpected response type")
        results = poll.result.results
        if len(results) != 1:
            raise RA2YRCppError(
                f"RA2YRCpp returned {len(results)} results for one blocking command"
            )

        result = results[0]
        if result.result_code != core.OK:
            detail = result.error_message or "unspecified command error"
            raise RA2YRCppError(f"RA2YRCpp command failed: {detail}")

        typed_response = type(command)()
        if not result.result.Unpack(typed_response):
            raise RA2YRCppError("RA2YRCpp returned a mismatched command result")
        return typed_response
