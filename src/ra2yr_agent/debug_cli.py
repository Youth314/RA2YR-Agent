"""Bounded, single-shot debugging through the public EnginePort safety boundary."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any

from .engine_port.api import EnginePort
from .observability import record, trace_context
from .runtime.instance import match_instances

# Dispatch stays explicit: method names never become arbitrary attribute access.
READS = {
    "get_game_info": (lambda p, a: p.get_game_info(**a), set()),
    "get_player_state": (lambda p, a: p.get_player_state(**a), set()),
    "get_production_state": (lambda p, a: p.get_production_state(**a), set()),
    "query_units": (lambda p, a: p.query_units(**a), {"type_name", "owner", "visible", "fields"}),
    "query_buildings": (lambda p, a: p.query_buildings(**a), {"type_name", "owner", "visible", "fields"}),
    "list_buildable": (lambda p, a: p.list_buildable(**a), {"include_unavailable", "kind", "line"}),
    "get_map_cells": (lambda p, a: p.get_map_cells(**a), {"x", "y", "width", "height", "fields"}),
    "query_groups": (lambda p, a: p.query_groups(), set()),
}
WRITES = {
    "order_units": (lambda p, a: p.order_units(**a), {"action"}, {"unit_ids": "units"}),
    "order_units_to_cell": (lambda p, a: p.order_units_to_cell(**a), {"action", "x", "y"}, {"unit_ids": "units"}),
    "order_units_to_target": (lambda p, a: p.order_units_to_target(**a), {"action"}, {"unit_ids": "units", "target_id": "target"}),
    "sell_buildings": (lambda p, a: p.sell_buildings(**a), set(), {"building_ids": "buildings"}),
    "set_building_repair": (lambda p, a: p.set_building_repair(**a), {"on"}, {"building_ids": "buildings"}),
    "set_primary_factory": (lambda p, a: p.set_primary_factory(**a), set(), {"building_id": "buildings"}),
    "set_rally_point": (lambda p, a: p.set_rally_point(**a), {"x", "y"}, {"building_id": "buildings"}),
    "unload_building": (lambda p, a: p.unload_building(**a), set(), {"building_id": "buildings"}),
    "redeploy_building": (lambda p, a: p.redeploy_building(**a), {"x", "y"}, {"building_id": "buildings"}),
    "produce": (lambda p, a: p.produce(**a), {"type", "count"}, {}),
    "control_production": (lambda p, a: p.control_production(**a), {"action", "line", "type"}, {}),
    "place_building": (lambda p, a: p.place_building(**a), {"type", "x", "y"}, {}),
    "set_group": (lambda p, a: p.set_group(**a), {"name"}, {"unit_ids": "units"}),
    "clear_group": (lambda p, a: p.clear_group(**a), {"name"}, set()),
    "launch_superweapon": (lambda p, a: p.launch_superweapon(**a),
                           {"superweapon", "x", "y"}, set()),
    "launch_chronosphere": (lambda p, a: p.launch_chronosphere(**a),
                            {"source_x", "source_y", "target_x", "target_y"}, set()),
}


def object_json(text: str) -> dict[str, Any]:
    if len(text.encode("utf-8")) > 65536:
        raise ValueError("JSON argument exceeds 65536 bytes")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("JSON argument must be an object")
    return value


def finite(value: float, name: str, minimum: float, maximum: float) -> None:
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")


def deadline_supported() -> bool:
    return (hasattr(signal, "setitimer") and hasattr(signal, "SIGALRM")
            and threading.current_thread() is threading.main_thread())


@contextmanager
def deadline(seconds: float):
    """Interrupt in the caller thread; never leave a timed-out worker submitting."""
    if not deadline_supported():
        raise ValueError("hard deadlines require Unix signals in the main thread")
    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise ValueError("an existing process alarm prevents a safe debug deadline")
    previous = signal.getsignal(signal.SIGALRM)

    def expired(signum, frame):
        raise TimeoutError("debug operation deadline exceeded; do not retry a write")

    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


class OutputLimit(ValueError):
    pass


class JsonOutput:
    def __init__(self, stream, limit: int):
        self.stream, self.remaining = stream, limit

    def emit(self, value: dict, *, error: bool = False) -> None:
        line = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        size = len(line.encode("utf-8"))
        # Keep room for one terminal error; never emit a truncated JSON document.
        if error and size > self.remaining:
            line = json.dumps({"ok": False, "error": "output_limit",
                               "completion_unknown": value.get("completion_unknown", False),
                               "retry": False}) + "\n"
            size = len(line.encode("utf-8"))
        if size + (0 if error else 384) > self.remaining:
            raise OutputLimit("output byte budget exhausted")
        self.stream.write(line)
        self.stream.flush()
        self.remaining -= size


def endpoint(args) -> int:
    if args.port is not None:
        if args.config is not None or args.seat is not None:
            raise ValueError("use --port or --config with --seat, not both")
        port = args.port
    else:
        if args.config is None or args.seat is None:
            raise ValueError("specify --port or both --config and --seat (zero-based)")
        config = object_json(Path(args.config).read_text(encoding="utf-8"))
        seats = match_instances(config)
        matches = [row for row in seats if row["seat"] == args.seat]
        if len(matches) != 1:
            raise ValueError("seat does not identify exactly one configured instance")
        port = matches[0]["port"]
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    return port


def selection_specs(specs: dict, required: dict[str, str]) -> None:
    if set(specs) != set(required):
        raise ValueError("--select must provide exactly: " + ", ".join(required))
    for name, spec in specs.items():
        if not isinstance(spec, dict) or set(spec) - {"kind", "query", "match"}:
            raise ValueError("selection supports kind, query and match only")
        kind = spec.get("kind")
        if kind not in ("units", "buildings") or required[name] not in (kind, "target"):
            raise ValueError("selection kind does not match the command argument")
        query, match = spec.get("query", {}), spec.get("match", {})
        if not isinstance(query, dict) or set(query) - {"type_name", "owner", "visible"}:
            raise ValueError("selection query allows type_name, owner and visible; never old IDs")
        if not isinstance(match, dict) or set(match) - {"type_name", "position", "health", "is_mine", "owner_house_id"}:
            raise ValueError("selection match must use public row fields, never an old ID")
        if query.get("visible", True) is not True:
            raise ValueError("selections must be currently visible")
        if name != "target_id" and query.get("owner", "self") != "self":
            raise ValueError("command initiators must select owner=self")


def resolve_selections(port, specs: dict) -> dict:
    resolved = {}
    for name, spec in specs.items():
        query = {"visible": True, **spec.get("query", {}), "fields": ["*"]}
        if name != "target_id":
            query["owner"] = "self"
        kind = spec["kind"]
        result = port.query_units(**query) if kind == "units" else port.query_buildings(**query)
        rows = [row for row in result[kind]
                if all(row.get(key) == value for key, value in spec.get("match", {}).items())]
        if len(rows) != 1:
            raise ValueError(f"selection {name} matched {len(rows)} objects; exactly one required")
        object_id = rows[0]["id"]
        if type(object_id) is not int or object_id < 0:
            raise ValueError("query returned an invalid pool ID")
        resolved[name] = [object_id] if name in ("unit_ids", "building_ids") else object_id
    return resolved


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--host", default="127.0.0.1")
    result.add_argument("--port", type=int)
    result.add_argument("--config", type=Path)
    result.add_argument("--seat", type=int)
    result.add_argument("--timeout", type=float, default=5.0)
    result.add_argument("--max-bytes", type=int, default=1024 * 1024)
    sub = result.add_subparsers(dest="mode", required=True)
    for mode in ("query", "watch", "call"):
        command = sub.add_parser(mode)
        command.add_argument("method", choices=sorted(WRITES if mode == "call" else READS))
        command.add_argument("--args", default="{}")
        if mode == "call":
            command.add_argument("--confirm", action="store_true")
            command.add_argument("--select", default="{}")
        elif mode == "watch":
            command.add_argument("--duration", type=float, default=10.0)
            command.add_argument("--count", type=int, default=10)
            command.add_argument("--interval", type=float, default=1.0)
    return result


def main(argv=None, *, port_factory=None, output=None, clock=None, sleep=None) -> int:
    args = parser().parse_args(argv)
    output = sys.stdout if output is None else output
    clock = time.monotonic if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    writer = JsonOutput(output, args.max_bytes if 1024 <= args.max_bytes <= 16 * 1024 * 1024 else 1024)
    port = None
    attempted = False
    with trace_context() as trace:
        try:
            finite(args.timeout, "timeout", 0.01, 120)
            if not 1024 <= args.max_bytes <= 16 * 1024 * 1024:
                raise ValueError("max-bytes must be between 1024 and 16777216")
            if not deadline_supported():
                raise ValueError("hard deadlines require Unix signals in the main thread")
            connection_port = endpoint(args)
            parameters = object_json(args.args)
            if args.mode == "call":
                if not args.confirm:
                    raise ValueError("call requires --confirm; nothing was submitted")
                dispatch, allowed, required = WRITES[args.method]
                if set(parameters) - allowed:
                    raise ValueError("unsupported arguments; pool IDs/groups must come from --select")
                specs = object_json(args.select)
                selection_specs(specs, required)
            else:
                dispatch, allowed = READS[args.method]
                if set(parameters) - allowed:
                    raise ValueError("unsupported query arguments (pool IDs cannot cross CLI processes)")
            if args.mode == "watch":
                finite(args.duration, "duration", 0.01, 3600)
                finite(args.interval, "interval", 0.01, 3600)
                if not 1 <= args.count <= 10000:
                    raise ValueError("count must be between 1 and 10000")
            record("debug_started", command=args.method, port=connection_port)
            started = clock()
            # Constructor bootstrap also shares the watch budget and is never retried.
            with deadline(min(args.timeout, args.duration) if args.mode == "watch" else args.timeout):
                port = (EnginePort if port_factory is None else port_factory)(
                    host=args.host, port=connection_port, timeout=args.timeout)
            count = args.count if args.mode == "watch" else 1
            for index in range(count):
                remaining = args.duration - (clock() - started) if args.mode == "watch" else args.timeout
                if remaining <= 0:
                    break
                with deadline(min(args.timeout, remaining)):
                    if args.mode == "call":
                        parameters = {**parameters, **resolve_selections(port, specs)}
                        attempted = True
                    value = dispatch(port, parameters)
                record("debug_result", command=args.method, result="ok", count=index + 1)
                writer.emit({"ok": True, "trace_id": trace, "method": args.method, "index": index,
                             "result": value, "retry": False})
                if index + 1 < count:
                    remaining = args.duration - (clock() - started)
                    if remaining <= 0:
                        break
                    sleep(min(args.interval, remaining))
            return 0
        except (Exception, KeyboardInterrupt) as exc:
            record("debug_failed", command=args.method, result="error", error_code=type(exc).__name__,
                   completion_unknown=attempted)
            # Do not include arbitrary exception text (transport errors may contain secrets).
            message = str(exc) if isinstance(exc, (ValueError, TimeoutError)) else "operation failed"
            writer.emit({"ok": False, "trace_id": trace, "error": type(exc).__name__, "message": message[:120],
                         "completion_unknown": attempted, "retry": False}, error=True)
            return 2
        finally:
            if port is not None:
                try:
                    port.close()
                except Exception:
                    record("debug_close_failed", command=args.method, result="error")


if __name__ == "__main__":
    raise SystemExit(main())
