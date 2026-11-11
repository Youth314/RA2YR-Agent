"""Dedicated, receive-only RA2YRCpp event stream; command sockets stay untouched."""

from __future__ import annotations

import logging
import socket
from threading import Event, Lock, Thread, current_thread
from typing import Any, Callable, Mapping

from .client import RA2YRCppClient
from .protocol import ProtocolBootstrapError, load_protocol
from .websocket import WebSocketConnection, WebSocketError

LOG = logging.getLogger(__name__)
MAX_EVENT_BYTES = 64 * 1024

#: Game event published for the radar notifications the native hook observes.
RADAR_EVENT = "radar_event"

#: Native hook publications, keyed by the engine's RadarEventType value. Types
#: 0-2 are map-trigger only and 3/4/6/7 have dedicated events, so they never
#: arrive here. The names match the enum so a reader can trace them back.
RADAR_EVENT_NAMES = {
    5: "enemy_sensed",
    8: "unit_repaired",
    9: "building_infiltrated",
    10: "building_captured",
    11: "beacon_placed",
    12: "superweapon_detected",
    13: "superweapon_activated",
    14: "bridge_repaired",
    15: "garrison_abandoned",
    16: "ally_base_attacked",
}

#: RadarEventClass::Create suppresses a repeat after the hook has already fired,
#: so a burst of same-type records around one cell is collapsed here. The engine
#: itself keeps a ping alive for 100-600 frames; this window only removes the
#: immediate duplicates and leaves the rest to the consumers.
RADAR_EVENT_QUIET_FRAMES = 8
RADAR_EVENT_QUIET_CELLS = 3


def _event_int(value: Any) -> int | None:
    """Struct stores every number as a double; reject anything not integral."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


class RadarEventFilter:
    """Name and de-duplicate `radar_event` payloads from the native hook.

    The native hook runs before the engine's own suppression, so it can report a
    ping the player never received. Dropping same-type records that stay within a
    few cells and frames restores the one-notification-per-burst behaviour without
    reading any extra game memory. The window is anchored on the last record seen,
    so a burst keeps collapsing until it has been quiet for `quiet_frames`.
    """

    def __init__(self, *, quiet_frames: int = RADAR_EVENT_QUIET_FRAMES,
                 quiet_cells: int = RADAR_EVENT_QUIET_CELLS) -> None:
        self._quiet_frames = quiet_frames
        self._quiet_cells = quiet_cells
        self._last: dict[int, tuple[int, int, int]] = {}

    def reset(self) -> None:
        """First event of a new stream, so frames from the old one cannot match."""
        self._last.clear()

    def decode(self, data: Mapping[str, Any], frame: int) -> dict[str, Any] | None:
        """Return the payload to deliver, or None for a repeat or a bad record."""
        payload = dict(data)
        kind = _event_int(payload.get("type"))
        x = _event_int(payload.get("cell_x"))
        y = _event_int(payload.get("cell_y"))
        if kind is None or x is None or y is None:
            # A record without a type or place cannot be interpreted; dropping it
            # keeps a protocol mismatch visible as missing events, not wrong ones.
            return None
        payload["type"], payload["cell_x"], payload["cell_y"] = kind, x, y
        name = RADAR_EVENT_NAMES.get(kind)
        if name is not None:
            payload["name"] = name
        previous = self._last.get(kind)
        self._last[kind] = (frame, x, y)
        if previous is None:
            return payload
        last_frame, last_x, last_y = previous
        if (0 <= frame - last_frame <= self._quiet_frames
                and abs(x - last_x) <= self._quiet_cells
                and abs(y - last_y) <= self._quiet_cells):
            return None
        return payload


def port_open(host: str, port: int, *, timeout: float = 0.2) -> bool:
    """Whether the game bridge accepts connections right now."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class EventStreamClient:
    """Own one reconnecting receiver. No game observations are polled here.

    Connections start at the server's current sequence, without history replay.
    Gaps and reconnects are reported as control records and logged, because the
    stream cannot replay what it lost; consumers must re-read state instead.
    A quiet stream is not a disconnect. Call close() to unblock recv.
    """

    def __init__(self, host: str, port: int, sink: Callable[[dict[str, Any]], None],
                 *, timeout: float = 2.0, retry_delay: float = 1.0,
                 port_poll: float = 0.5) -> None:
        validated = RA2YRCppClient(host=host, port=port, timeout=timeout)
        self._host, self._port = validated.host, validated.port
        self._timeout = timeout
        self._retry_delay = retry_delay
        self._port_poll = port_poll
        self._sink = sink
        self._stop = Event()
        self._lock = Lock()
        self._connection: WebSocketConnection | None = None
        self._thread: Thread | None = None
        self._previous_stream: str | None = None
        self._previous_sequence = 0
        self._radar = RadarEventFilter()

    def start(self) -> None:
        """Start once; a stopped receiver is not reusable."""
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._thread = Thread(target=self._run, name="ra2yr-events", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            connection, thread = self._connection, self._thread
        if connection is not None:
            connection.abort()
        if thread is not None and thread is not current_thread():
            # A peer that stalls mid-handshake must not hold up retirement.
            thread.join(timeout=max(2 * self._timeout, 5.0))

    def _deliver(self, envelope: dict[str, Any]) -> None:
        if self._stop.is_set():
            return
        try:
            self._sink(envelope)
        except Exception:
            LOG.exception("RA2YR event subscriber failed")

    @staticmethod
    def _decode(payload: bytes, core: Any) -> Any:
        if len(payload) > MAX_EVENT_BYTES:
            raise WebSocketError("event stream message exceeds 64 KiB")
        message = core.EventStreamMessage()
        try:
            message.ParseFromString(payload)
        except Exception as exc:
            raise WebSocketError("invalid event stream protobuf") from exc
        if not message.stream_id or len(message.stream_id) > 128:
            raise WebSocketError("invalid event stream identity")
        if message.WhichOneof("body") is None:
            raise WebSocketError("event stream message has no body")
        return message

    def _receive(self, connection: WebSocketConnection, core: Any) -> None:
        from google.protobuf.json_format import MessageToDict

        hello = self._decode(connection.recv(), core)
        if hello.WhichOneof("body") != "hello" or hello.hello.protocol_version != 1:
            raise WebSocketError("expected event stream protocol version 1 hello")
        stream, sequence = hello.stream_id, int(hello.sequence)
        if self._previous_stream is not None:
            LOG.warning(
                "RA2YR event stream reconnected; continuity was lost "
                "(stream %s -> %s, sequence %s -> %s); re-read state",
                self._previous_stream, stream, self._previous_sequence, sequence)
            self._deliver({
                "event": "event_stream_resync_required", "frame": 0,
                "data": {"reason": "reconnected", "stream_id": stream,
                         "sequence": sequence, "previous_stream_id": self._previous_stream,
                         "previous_sequence": self._previous_sequence},
                "interrupt": False,
            })
        self._previous_stream, self._previous_sequence = stream, sequence
        # Radar de-duplication keys on frames, so a new stream starts empty.
        self._radar.reset()
        # Bound the hello wait, but let an established stream remain silent.
        # Shutdown uses abort(), so no polling timeout can lose a partial frame.
        connection.set_read_timeout(None)
        gap_reported = False
        while not self._stop.is_set():
            message = self._decode(connection.recv(), core)
            if message.stream_id != stream:
                raise WebSocketError("event stream identity changed without a hello")
            kind = message.WhichOneof("body")
            if kind == "gap":
                if not message.gap.dropped:
                    raise WebSocketError("event stream gap must report dropped records")
                gap_reported = True
                LOG.warning("RA2YR event stream dropped %d record(s)",
                            int(message.gap.dropped))
                self._deliver({
                    "event": "event_stream_gap", "frame": 0,
                    "data": {"stream_id": stream, "dropped": int(message.gap.dropped)},
                    "interrupt": False,
                })
                continue
            if kind != "event":
                raise WebSocketError("unexpected event stream hello")
            incoming = int(message.sequence)
            if incoming <= sequence:
                raise WebSocketError("event stream sequence is not increasing")
            if incoming > sequence + 1 and not gap_reported:
                LOG.warning("RA2YR event stream skipped %d record(s)",
                            incoming - sequence - 1)
                self._deliver({
                    "event": "event_stream_gap", "frame": 0,
                    "data": {"stream_id": stream, "dropped": incoming - sequence - 1},
                    "interrupt": False,
                })
            gap_reported = False
            event = message.event
            if not event.event.strip() or len(event.event.encode("utf-8")) > 64:
                raise WebSocketError("invalid game event name")
            data = MessageToDict(event.data, preserving_proto_field_name=True)
            sequence = incoming
            self._previous_sequence = sequence
            if event.event == RADAR_EVENT:
                data = self._radar.decode(data, int(event.frame))
                if data is None:
                    continue
            self._deliver({"event": event.event, "frame": int(event.frame),
                           "data": data, "interrupt": bool(event.interrupt)})

    def _wait_for_game(self) -> bool:
        """Block until the bridge accepts a connection, or the receiver stops.

        The game is the authority on liveness: without it there is nothing to
        stream, and a failed connect only produces noise.
        """
        while not self._stop.is_set():
            if port_open(self._host, self._port):
                return True
            self._stop.wait(self._port_poll)
        return False

    def _run(self) -> None:
        last_error: str | None = None
        while not self._stop.is_set():
            if not self._wait_for_game():
                return
            connection: WebSocketConnection | None = None
            connected = False
            try:
                core = load_protocol().core
                if not hasattr(core, "EventStreamMessage"):
                    raise ProtocolBootstrapError("rebuild RA2YRCpp bindings for event streaming")
                connection = WebSocketConnection(
                    self._host, self._port, timeout=self._timeout,
                    path="/events", max_message_bytes=MAX_EVENT_BYTES)
                with self._lock:
                    self._connection = connection
                connection.connect()
                connected = True
                last_error = None
                LOG.info("RA2YR event stream connected to %s:%s", self._host, self._port)
                if not self._stop.is_set():
                    self._receive(connection, core)
            except Exception as exc:
                if not self._stop.is_set() and str(exc) != last_error:
                    LOG.warning("RA2YR event stream unavailable: %s", exc)
                    last_error = str(exc)
            finally:
                if connection is not None:
                    connection.abort()
                with self._lock:
                    self._connection = None
                if connected and not self._stop.is_set():
                    LOG.info("RA2YR event stream disconnected; waiting for the game")
            if self._stop.wait(self._retry_delay):
                break
