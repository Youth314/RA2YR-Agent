"""Submit-and-poll execution for RA2YRCpp's asynchronous commands.

The service answers a one-shot HTTP request before an async command has run and
then destroys that request's result queue, so async commands need a connection
that stays open. Results are matched by command id; an empty poll only means the
command has not finished yet and must never be resent.
"""

from __future__ import annotations

import time
import os

from ra2yr_agent.observability import record, trace_context, current_trace

from .client import RA2YRCppClient, RA2YRCppError, connection_failure_kind
from .protocol import ProtocolBootstrapError, load_protocol
from .websocket import WebSocketConnection, WebSocketError

#: Async commands this client is allowed to submit. Game commands stay out
#: until they are exposed deliberately.
ASYNC_COMMAND_TYPES = frozenset(
    {
        "ra2yrproto.commands.BuildingRepair",
        "ra2yrproto.commands.LaunchSuperweapon",
        "ra2yrproto.commands.LaunchChronosphere",
        "ra2yrproto.commands.ListBuildable",
        "ra2yrproto.commands.PlaceBuilding",
        "ra2yrproto.commands.PlaceQuery",
        "ra2yrproto.commands.PlaceBeacon",
        "ra2yrproto.commands.ProductionControl",
        "ra2yrproto.commands.RemoveBeacon",
        "ra2yrproto.commands.SetBeaconText",
        "ra2yrproto.commands.SetPrimaryFactory",
        "ra2yrproto.commands.SetRallyPoint",
        "ra2yrproto.commands.UiClick",
        "ra2yrproto.commands.UiSequence",
        "ra2yrproto.commands.UiWaypointCheck",
        "ra2yrproto.commands.UiSelect",
        "ra2yrproto.commands.UiCommand",
        "ra2yrproto.commands.UiRightClick",
        "ra2yrproto.commands.UiSidebarTab",
        "ra2yrproto.commands.UiPlaceBuilding",
        "ra2yrproto.commands.UiSuperweapon",
        "ra2yrproto.commands.UiSidebarCameo",
        "ra2yrproto.commands.UnitOrder",
    }
)

POLL_TIMEOUT_MS = 250


class RA2YRCppNotSent(RA2YRCppError):
    """The command definitely did not reach the game."""


class RA2YRCppRejected(RA2YRCppError):
    """The game received the command and rejected it; the socket is healthy."""


class RA2YRCppUnknown(RA2YRCppError):
    """The command may have reached the game but completion is unknown."""


class RA2YRCppAsyncClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 14521,
                 *, timeout: float = 10.0,
                 connection: WebSocketConnection | None = None) -> None:
        validated = RA2YRCppClient(host=host, port=port, timeout=timeout)
        self._host = validated.host
        self._port = validated.port
        self._timeout = float(timeout)
        self._connection = connection or WebSocketConnection(
            self._host, self._port, timeout=self._timeout)
        self._proto = validated._proto
        self._retired = False

    @property
    def retired(self) -> bool:
        """This socket must not be used again; build a new client instead."""
        return self._retired

    def retire(self) -> None:
        """Drop this socket without claiming the last command never ran.

        Retirement is what keeps an unknown outcome attached to the command that
        caused it instead of disabling every later command in the process.
        """
        self._retired = True
        try:
            self._connection.close()
        except Exception:  # pragma: no cover - closing must never mask the cause
            pass

    def close(self) -> None:
        self.retire()

    def _rpc(self, envelope, deadline: float | None = None) -> object:
        self._connection.send(envelope.SerializeToString())
        payload = self._connection.recv(deadline)
        response = self._proto.core.Response()
        try:
            response.ParseFromString(payload)
        except Exception as exc:
            raise RA2YRCppError("RA2YRCpp returned an invalid protobuf response") from exc
        if response.code != self._proto.core.OK:
            message = self._proto.core.TextResponse()
            if response.body.Unpack(message):
                raise RA2YRCppError(f"RA2YRCpp rejected command: {message.message}")
            raise RA2YRCppError("RA2YRCpp rejected command")
        return response

    def _poll(self, queue_id: int, deadline: float | None = None) -> object:
        core = self._proto.core
        args = core.PollResults()
        args.args.queue_id = queue_id
        args.args.timeout = POLL_TIMEOUT_MS
        request = core.Command(command_type=core.POLL_BLOCKING)
        request.command.Pack(args)
        response = self._rpc(request, deadline)
        polled = core.PollResults()
        if not response.body.Unpack(polled):
            raise RA2YRCppError("RA2YRCpp returned an unexpected poll response")
        return polled

    def execute(self, command: object) -> object:
        """Submit once; evidence failures never replay or change the command."""
        name = getattr(getattr(command, "DESCRIPTOR", None), "full_name", None)
        started = time.monotonic()
        retired_before = self._retired
        seat = os.environ.get("RA2YR_SEAT") or f"port-{self._port}"
        with trace_context():
            record("command.begin", seat=seat, command=name, port=self._port)
            try:
                result = self._execute(command)
            except Exception as exc:
                kind = connection_failure_kind(exc.__cause__ or exc)
                record("command.error", seat=seat, command=name,
                       error_code=kind if kind != "unavailable" else type(exc).__name__,
                       completion_unknown=self._retired and not retired_before,
                       duration_ms=(time.monotonic()-started)*1000)
                raise
            record("command.receipt", seat=seat, command=name, result="received",
                   duration_ms=(time.monotonic()-started)*1000)
            return result

    def _execute(self, command: object) -> object:
        """Submit one async command and return its typed result."""
        if self._retired:
            raise RA2YRCppNotSent(
                "this connection was retired after an earlier failure; "
                "a new connection is required")
        descriptor = getattr(command, "DESCRIPTOR", None)
        name = getattr(descriptor, "full_name", None)
        if name not in ASYNC_COMMAND_TYPES:
            raise RA2YRCppNotSent(f"{name} is not an allowed asynchronous command")

        core = self._proto.core
        envelope = core.Command(command_type=core.CLIENT_COMMAND, blocking=False)
        envelope.command.Pack(command)
        if "trace_id" in envelope.DESCRIPTOR.fields_by_name:
            envelope.trace_id = current_trace()
        try:
            self._connection.connect()
        except (OSError, WebSocketError, ProtocolBootstrapError) as exc:
            # Nothing was submitted, and WebSocketConnection leaves no socket
            # behind, so this client may still connect once the game is up.
            kind = connection_failure_kind(exc)
            label = {"refused": "refused", "timeout": "timed out"}.get(kind, "unavailable")
            raise RA2YRCppNotSent(
                f"RA2YRCpp connection {label} before command submission: {exc}") from exc
        # A send attempt may partially succeed, and losing the queue ACK does
        # not prove the game never received or executed this command.
        submitted = True
        try:
            record("command.send_attempt", seat=os.environ.get("RA2YR_SEAT") or f"port-{self._port}", command=name)
            response = self._rpc(envelope)
            ack = core.RunCommandAck()
            if not response.body.Unpack(ack):
                raise RA2YRCppUnknown(
                    "RA2YRCpp returned an unexpected response type; completion is "
                    "unknown; do not automatically retry")
            record("command.ack", seat=os.environ.get("RA2YR_SEAT") or f"port-{self._port}",
                   command=name, command_id=ack.id, queue_id=ack.queue_id)
            deadline = time.monotonic() + self._timeout
            while time.monotonic() < deadline:
                polled = self._poll(ack.queue_id, deadline)
                for result in polled.result.results:
                    if result.command_id != ack.id:
                        continue
                    if result.result_code != core.OK:
                        # A matched engine error is a completed request, not a
                        # missing receipt. It must not disable unrelated orders.
                        submitted = False
                        raise RA2YRCppRejected(
                            f"RA2YRCpp command failed: "
                            f"{result.error_message or 'unspecified command error'}")
                    typed = type(command)()
                    if not result.result.Unpack(typed):
                        raise RA2YRCppUnknown(
                            "RA2YRCpp returned a mismatched command result; completion is "
                            "unknown; do not automatically retry")
                    submitted = False
                    return typed
        except (RA2YRCppNotSent, RA2YRCppRejected):
            raise
        except RA2YRCppUnknown:
            self.retire()
            raise
        except Exception as exc:
            # Only an unmatched submission is uncertain. A definite engine
            # rejection leaves the socket healthy for a later, distinct order.
            if not submitted:
                raise
            self.retire()
            raise RA2YRCppUnknown(
                "RA2YRCpp command completion is unknown; do not automatically retry "
                f"or resend it on this connection: {exc}") from exc
        self.retire()
        raise RA2YRCppUnknown(
            "RA2YRCpp command completion is unknown; do not automatically retry "
            "or resend it on this connection")
