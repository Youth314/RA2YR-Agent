"""One-request binary HTTP transport for RA2YRCpp's local service."""

from __future__ import annotations

import errno
import ipaddress
import math
import socket
import os
import time

from ra2yr_agent.observability import record, trace_context, current_trace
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


def connection_failure_kind(error: BaseException) -> str:
    """Classify common socket failures without confusing refusal and timeout."""
    cause = error.reason if isinstance(error, URLError) else error
    error_number = getattr(cause, "errno", None)
    text = str(cause).casefold()
    if isinstance(cause, (TimeoutError, socket.timeout)) or error_number == errno.ETIMEDOUT \
            or "timed out" in text or "timeout" in text:
        return "timeout"
    if isinstance(cause, ConnectionRefusedError) or error_number == errno.ECONNREFUSED \
            or "connection refused" in text or "actively refused" in text:
        return "refused"
    if isinstance(cause, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) \
            or error_number in {errno.ECONNRESET, errno.ECONNABORTED, errno.EPIPE}:
        return "interrupted"
    return "unavailable"


def _frame_in_response(response: object) -> int | None:
    direct = getattr(response, "current_frame", None)
    if direct is not None:
        return int(direct)
    for parent in (response, getattr(response, "data", None)):
        for field in ("game_state", "state"):
            game_state = getattr(parent, field, None)
            frame = getattr(game_state, "current_frame", None)
            if frame is not None:
                return int(frame)
    return None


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
        self._last_observed_frame: int | None = None
        self._opener = build_opener(ProxyHandler({}))
        try:
            self._proto = load_protocol()
        except ProtocolBootstrapError as exc:
            raise RA2YRCppError(str(exc)) from exc

    @property
    def last_observed_frame(self) -> int | None:
        return self._last_observed_frame

    def execute(self, command: object) -> object:
        """Observe once, recording only bounded metadata rather than snapshots."""
        name = getattr(getattr(command, "DESCRIPTOR", None), "full_name", None)
        if name not in READ_ONLY_COMMAND_TYPES:
            raise RA2YRCppError("only GetSystemState, GetGameState, and ReadValue are allowed")
        seat = os.environ.get("RA2YR_SEAT") or f"port-{self.port}"
        started = time.monotonic()
        with trace_context():
            try:
                result = self._execute(command)
            except Exception as exc:
                cause = exc.__cause__ or exc
                record("query.error", seat=seat, command=name,
                       error_code=connection_failure_kind(cause), frame=self._last_observed_frame,
                       duration_ms=(time.monotonic()-started)*1000)
                raise
            if os.environ.get("RA2YR_DIAGNOSTIC_LOG") == "1":
                record("query.receipt", seat=seat, command=name, frame=self._last_observed_frame,
                       result="received", duration_ms=(time.monotonic()-started)*1000)
            return result

    def _execute(self, command: object) -> object:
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
        if "trace_id" in envelope.DESCRIPTOR.fields_by_name:
            envelope.trace_id = current_trace()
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
            kind = connection_failure_kind(exc)
            if kind == "refused":
                advice = "Check whether the game is running; the seat is bound with connect_seat."
                label = "refused"
            elif kind == "timeout":
                advice = "The game may be busy or unresponsive; check the match before retrying."
                label = "timed out"
            else:
                advice = "Check the game process and local service."
                label = "unavailable"
            last_frame = self._last_observed_frame
            frame_note = (f" Last successful frame: {last_frame}."
                          if last_frame is not None else "")
            raise RA2YRCppError(
                f"RA2YRCpp connection {label}. {advice} ({exc}).{frame_note}") from exc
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
        frame = _frame_in_response(typed_response)
        if frame is not None:
            self._last_observed_frame = frame
        return typed_response
