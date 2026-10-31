"""Offline, read-only helpers for comparing multiplayer desync evidence."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
from collections import Counter
from io import BytesIO
from datetime import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

MAX_SYNC_BYTES = 32 * 1024 * 1024
MAX_SESSION_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_SESSION_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_SESSION_LINE_BYTES = 4 * 1024 * 1024
OUTPUT_TIME_ZONE = ZoneInfo("Asia/Shanghai")

_HEADER_RE = re.compile(rb"^([A-Za-z][A-Za-z0-9 _-]*?)\s*:\s*(.*?)\s*$")
_HEADER_CRC_RE = re.compile(rb"^CRC\[(\d+)\]\s*=\s*([0-9A-Fa-f]{1,8})\s*$")
_TABLE_RE = re.compile(rb"^\*{4,}\s*(.*?)\s+CRCs\s*\*{4,}\s*$")
_TABLE_ROW_RE = re.compile(rb"^\s*(\d+)\s+(?:CRC\s*[:=]?\s*)?([0-9A-Fa-f]{1,8})\s*$")
_LAYER_RE = re.compile(rb"^>>>>\s*MAP LAYER\s+(\d+)\s*<<<<$")
_OBJECT_RE = re.compile(
    rb"^Object\s+(\d+)\s*:\s*([0-9A-Fa-f]{1,16})"
    rb"(?:\s+(?!Owner\s*:)(\S+))?"
    rb"(?:\s*\(Type\s*:\s*(\d+)\((.*?)\)\))?"
    rb"(?:\s+Owner\s*:\s*(.*?))?\s*$"
)
_HEADER_FIELDS = frozenset({
    "Frames", "My Frame", "Average FPS", "Max MaxAhead", "Latency",
    "Game speed", "FrameSendRate",
})
_EVENT_FIELDS = ("Type", "Frame", "ID", "CRC", "CommandCount", "Delay")
_INTEGER_EVENT_FIELDS = {"Type", "Frame", "ID", "CommandCount", "Delay"}
_GAME_TOOL_PREFIX = "mcp__ra2yr__"
_ARGUMENT_FIELDS = {
    "set_building_repair": ("building_ids", "on"),
    "set_rally_point": ("building_id", "x", "y"),
    "sell_buildings": ("building_ids",),
    "redeploy_building": ("building_id", "x", "y"),
    "set_primary_factory": ("building_id",),
    "unload_building": ("building_id",),
    "launch_superweapon": ("superweapon", "x", "y"),
    "launch_chronosphere": ("source_x", "source_y", "target_x", "target_y"),
    "order_units": ("unit_ids", "action"),
    "order_units_to_target": ("unit_ids", "action", "target_id"),
    "order_units_to_cell": ("unit_ids", "action", "x", "y"),
    "produce": ("type_id",),
    "place_building": ("type_id", "x", "y"),
}
_RESULT_FIELDS = (
    "action", "unit_ids", "building_ids", "building_id", "on", "superweapon", "cell",
    "source", "target", "submitted", "requested", "skipped", "dispatched",
    "source_activated", "destination_dispatched", "frame",
)


class _ZstdInBuffer(ctypes.Structure):
    _fields_ = [("src", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


class _ZstdOutBuffer(ctypes.Structure):
    _fields_ = [("dst", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


def _diagnostic(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "message": message, **details}


def _ascii(value: bytes) -> str:
    return value.decode("ascii", errors="backslashreplace")


def _crc(raw: bytes) -> dict[str, Any]:
    text = raw.decode("ascii").lower()
    return {"raw": text, "value": int(text, 16)}


def parse_sync_dump(data: bytes, *, source: str = "<bytes>") -> dict[str, Any]:
    """Parse SYNC dump structure without assuming a text encoding."""
    if not isinstance(data, bytes):
        raise TypeError("SYNC dump input must be bytes")
    if len(data) > MAX_SYNC_BYTES:
        raise ValueError(f"SYNC dump exceeds {MAX_SYNC_BYTES} bytes")

    diagnostics: list[dict[str, Any]] = []
    crcrlf = data.count(b"\r\r\n")
    if crcrlf:
        diagnostics.append(_diagnostic(
            "extra_carriage_return", "CRCRLF line endings were normalized",
            count=crcrlf,
        ))
    normalized = data.replace(b"\r\r\n", b"\r\n")
    bare_cr = len(re.findall(rb"(?<!\r)\r(?!\n)", normalized))
    if bare_cr:
        diagnostics.append(_diagnostic(
            "bare_carriage_return", "bare CR line endings were retained as separators",
            count=bare_cr,
        ))
    try:
        data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        diagnostics.append(_diagnostic(
            "invalid_utf8", "dump contains non-UTF-8 bytes; ASCII structure was parsed",
            offset=exc.start, bytes=data[exc.start:exc.end].hex(),
        ))
    control_samples = []
    control_count = 0
    for offset, byte in enumerate(data):
        if byte < 0x20 and byte not in (0x09, 0x0a, 0x0d):
            control_count += 1
            if len(control_samples) < 16:
                control_samples.append({"offset": offset, "byte": f"{byte:02x}"})
    if control_count:
        diagnostics.append(_diagnostic(
            "control_bytes", "control bytes were retained in raw fields",
            count=control_count, samples=control_samples,
        ))
    if b"\x00" in data:
        diagnostics.append(_diagnostic("nul_byte", "dump contains NUL bytes"))

    lines = normalized.splitlines()
    header: dict[str, str] = {}
    header_crc: dict[int, dict[str, Any]] = {}
    offending: dict[str, Any] = {}
    crc_sections: list[dict[str, Any]] = []
    map_layers: dict[int, list[dict[str, Any]]] = {}
    current_section: tuple[str, Any] | None = None
    in_header = True
    in_offending = False
    offending_seen = False
    section_occurrences: Counter[str] = Counter()

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            if in_offending:
                in_offending = False
            continue

        layer_match = _LAYER_RE.match(line)
        if layer_match:
            in_header = False
            in_offending = False
            current_section = None
            layer = int(layer_match.group(1))
            if layer in map_layers:
                diagnostics.append(_diagnostic(
                    "duplicate_map_layer", "map layer header appeared more than once",
                    line=line_number, layer=layer,
                ))
            map_layers.setdefault(layer, [])
            current_section = ("layer", layer)
            continue

        table_match = _TABLE_RE.match(line)
        if table_match:
            in_header = False
            in_offending = False
            name = _ascii(table_match.group(1)).strip()
            section_occurrences[name] += 1
            key = name if section_occurrences[name] == 1 else f"{name}#{section_occurrences[name]}"
            if section_occurrences[name] > 1:
                diagnostics.append(_diagnostic(
                    "duplicate_crc_section", "CRC section name appeared more than once",
                    line=line_number, name=name,
                ))
            section = {
                "name": name, "key": key, "line": line_number,
                "entries": {}, "rows": [], "duplicates": [],
            }
            crc_sections.append(section)
            current_section = ("crc", section)
            continue

        if line.lower().startswith(b"offending event:"):
            in_header = False
            in_offending = True
            offending_seen = True
            if offending:
                diagnostics.append(_diagnostic(
                    "duplicate_offending_event", "multiple Offending event blocks found",
                    line=line_number,
                ))
            current_section = ("offending", offending)
            continue

        if current_section and current_section[0] == "layer":
            if line.startswith(b"Object"):
                match = _OBJECT_RE.match(line)
                if not match:
                    diagnostics.append(_diagnostic(
                        "unparsed_object_row", "object row did not match the known shape",
                        line=line_number, layer=current_section[1], raw=_ascii(line),
                    ))
                    continue
                ordinal, address, kind, type_id, type_name, owner = match.groups()
                map_layers[current_section[1]].append({
                    "ordinal": int(ordinal),
                    "address": address.decode("ascii").lower(),
                    "kind": _ascii(kind) if kind is not None else None,
                    "type_id": int(type_id) if type_id is not None else None,
                    "type_name": _ascii(type_name) if type_name is not None else None,
                    "owner": _ascii(owner) if owner is not None else None,
                    "line": line_number,
                    "raw": _ascii(line),
                })
            continue

        if current_section and current_section[0] == "crc":
            match = _TABLE_ROW_RE.match(line)
            if match:
                index = int(match.group(1))
                value = _crc(match.group(2))
                section = current_section[1]
                section["rows"].append({"index": index, "crc": value, "line": line_number})
                if index in section["entries"]:
                    previous = section["entries"][index]
                    duplicate = {"index": index, "previous": previous, "value": value}
                    section["duplicates"].append(duplicate)
                    diagnostics.append(_diagnostic(
                        "duplicate_crc_row", "CRC table index appeared more than once",
                        line=line_number, section=section["name"], index=index,
                        previous=previous, duplicate=value,
                    ))
                else:
                    section["entries"][index] = value
            elif line.lower().startswith(b"index"):
                continue
            elif re.match(rb"^\d+\b", line):
                diagnostics.append(_diagnostic(
                    "malformed_crc_row", "CRC table row has an invalid index or value",
                    line=line_number, section=current_section[1]["name"], raw=_ascii(line),
                ))
            continue

        if in_offending:
            match = _HEADER_RE.match(line)
            if not match:
                diagnostics.append(_diagnostic(
                    "unparsed_offending_field", "unrecognized Offending event line",
                    line=line_number, raw=_ascii(line),
                ))
                continue
            key = _ascii(match.group(1)).strip()
            if key not in _EVENT_FIELDS:
                continue
            value = match.group(2).strip()
            if key in offending:
                diagnostics.append(_diagnostic(
                    "duplicate_offending_field", "Offending event field appeared more than once",
                    line=line_number, field=key,
                ))
                continue
            if key == "CRC":
                if not re.fullmatch(rb"[0-9A-Fa-f]{1,8}", value):
                    diagnostics.append(_diagnostic(
                        "invalid_offending_crc", "Offending event CRC is not 1-8 hex digits",
                        line=line_number, raw=_ascii(value),
                    ))
                    offending[key] = {"raw": _ascii(value), "value": None}
                else:
                    offending[key] = _crc(value)
            elif key in _INTEGER_EVENT_FIELDS:
                if not re.fullmatch(rb"\d+", value):
                    diagnostics.append(_diagnostic(
                        "invalid_offending_integer", "Offending event field is not an integer",
                        line=line_number, field=key, raw=_ascii(value),
                    ))
                    offending[key] = None
                else:
                    offending[key] = int(value)
            continue

        if in_header:
            crc_match = _HEADER_CRC_RE.match(line)
            if crc_match:
                index = int(crc_match.group(1))
                if index in header_crc:
                    diagnostics.append(_diagnostic(
                        "duplicate_header_crc", "header CRC index appeared more than once",
                        line=line_number, index=index,
                    ))
                header_crc[index] = _crc(crc_match.group(2))
                continue
            if line.startswith(b"CRC["):
                diagnostics.append(_diagnostic(
                    "malformed_header_crc", "header CRC row has an invalid index or value",
                    line=line_number, raw=_ascii(line),
                ))
                continue
            match = _HEADER_RE.match(line)
            if match:
                key = _ascii(match.group(1)).strip()
                if key not in _HEADER_FIELDS:
                    continue
                if key in header:
                    diagnostics.append(_diagnostic(
                        "duplicate_header_field", "header field appeared more than once",
                        line=line_number, field=key,
                    ))
                else:
                    header[key] = _ascii(match.group(2).strip())

    if not header:
        diagnostics.append(_diagnostic("missing_header", "no header fields were recognized"))
    if not offending_seen:
        diagnostics.append(_diagnostic("missing_offending_event", "no Offending event block found"))
    missing_event_fields = [field for field in _EVENT_FIELDS if field not in offending]
    if offending_seen and missing_event_fields:
        diagnostics.append(_diagnostic(
            "incomplete_offending_event", "Offending event block is missing fields",
            fields=missing_event_fields,
        ))
    return {
        "source": source,
        "header": header,
        "frames": _header_integer(header, "Frames"),
        "my_frame": _header_integer(header, "My Frame"),
        "header_crc": header_crc,
        "offending_event": offending,
        "crc_sections": crc_sections,
        "map_layers": map_layers,
        "diagnostics": diagnostics,
    }


def _header_integer(header: dict[str, str], key: str) -> int | None:
    value = header.get(key)
    return int(value) if value is not None and re.fullmatch(r"\d+", value) else None


def _object_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (row["address"], row["kind"], row["type_id"], row["type_name"], row["owner"])


def _object_counts(rows: list[dict[str, Any]]) -> Counter[tuple[Any, ...]]:
    return Counter(_object_key(row) for row in rows)


def compare_sync_dumps(
    left_data: bytes,
    right_data: bytes,
    *,
    left_name: str = "left",
    right_name: str = "right",
) -> dict[str, Any]:
    """Compare fields and per-layer objects; differences are evidence, not causes."""
    left = parse_sync_dump(left_data, source=left_name)
    right = parse_sync_dump(right_data, source=right_name)
    crc_indices = sorted(set(left["header_crc"]) | set(right["header_crc"]))
    header_crc_differences = [
        {"index": i,
         "left": left["header_crc"].get(i),
         "right": right["header_crc"].get(i)}
        for i in crc_indices
        if _crc_value(left["header_crc"].get(i)) != _crc_value(right["header_crc"].get(i))
    ]

    left_event_crc = _crc_value(left["offending_event"].get("CRC"))
    right_event_crc = _crc_value(right["offending_event"].get("CRC"))
    left_matches = [i for i, value in right["header_crc"].items()
                    if value["value"] == left_event_crc] if left_event_crc is not None else []
    right_matches = [i for i, value in left["header_crc"].items()
                     if value["value"] == right_event_crc] if right_event_crc is not None else []

    left_sections = {section["key"]: section for section in left["crc_sections"]}
    right_sections = {section["key"]: section for section in right["crc_sections"]}
    crc_section_differences = []
    for key in sorted(set(left_sections) | set(right_sections)):
        l_section = left_sections.get(key, {"name": key, "entries": {}})
        r_section = right_sections.get(key, {"name": key, "entries": {}})
        entries = sorted(set(l_section["entries"]) | set(r_section["entries"]))
        differences = [
            {"index": i, "left": l_section["entries"].get(i),
             "right": r_section["entries"].get(i)}
            for i in entries
            if _crc_value(l_section["entries"].get(i)) != _crc_value(r_section["entries"].get(i))
        ]
        left_duplicates = l_section.get("duplicates", [])
        right_duplicates = r_section.get("duplicates", [])
        duplicate_signatures_differ = (
            _duplicate_crc_signature(left_duplicates)
            != _duplicate_crc_signature(right_duplicates)
        )
        if (differences or duplicate_signatures_differ or key not in left_sections
                or key not in right_sections):
            crc_section_differences.append({
                "name": l_section.get("name", r_section.get("name", key)),
                "left_rows": len(l_section.get("rows", [])),
                "right_rows": len(r_section.get("rows", [])),
                "differences": differences,
                "duplicate_rows": ({"left": left_duplicates, "right": right_duplicates}
                                    if duplicate_signatures_differ else None),
            })

    object_differences = []
    for layer in sorted(set(left["map_layers"]) | set(right["map_layers"])):
        left_rows = left["map_layers"].get(layer, [])
        right_rows = right["map_layers"].get(layer, [])
        left_counts, right_counts = _object_counts(left_rows), _object_counts(right_rows)
        added_keys = list((right_counts - left_counts).elements())
        removed_keys = list((left_counts - right_counts).elements())
        if added_keys or removed_keys:
            def rows_for(keys: list[tuple[Any, ...]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
                remaining = Counter(keys)
                result = []
                for row in rows:
                    key = _object_key(row)
                    if remaining[key]:
                        result.append(row)
                        remaining[key] -= 1
                return result
            object_differences.append({
                "layer": layer,
                "left_rows": len(left_rows),
                "right_rows": len(right_rows),
                "added_on_right": rows_for(added_keys, right_rows),
                "removed_from_right": rows_for(removed_keys, left_rows),
            })

    return {
        "frames": {left_name: left["frames"], right_name: right["frames"]},
        "same_frame": left["frames"] is not None and left["frames"] == right["frames"],
        "my_frames": {left_name: left["my_frame"], right_name: right["my_frame"]},
        "offending_events": {
            left_name: left["offending_event"], right_name: right["offending_event"],
        },
        "offending_crc_matches": {
            f"{left_name}_offending_crc_in_{right_name}_header": left_matches,
            f"{right_name}_offending_crc_in_{left_name}_header": right_matches,
        },
        "header_crc_differences": header_crc_differences,
        "crc_section_differences": crc_section_differences,
        "map_layer_object_differences": object_differences,
        "diagnostics": {left_name: left["diagnostics"], right_name: right["diagnostics"]},
        "interpretation": "Reported differences are evidence only; this tool does not infer a root cause.",
    }


def _crc_value(value: dict[str, Any] | None) -> int | None:
    return value.get("value") if isinstance(value, dict) else None


def _duplicate_crc_signature(duplicates: list[dict[str, Any]]) -> list[tuple[int, int | None, int | None]]:
    return sorted((item["index"], _crc_value(item["previous"]), _crc_value(item["value"]))
                  for item in duplicates)


def _read_limited(path: Path, limit: int, description: str) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{description} exceeds {limit} bytes: {path.name}")
    return data


def _decompress_zstd(path: Path) -> bytes:
    compressed = _read_limited(path, MAX_SESSION_COMPRESSED_BYTES, "compressed session")
    library_name = ctypes.util.find_library("zstd")
    if not library_name:
        raise RuntimeError("libzstd is unavailable; pass an uncompressed session JSONL file instead")
    lib = ctypes.CDLL(library_name)
    lib.ZSTD_createDStream.restype = ctypes.c_void_p
    lib.ZSTD_initDStream.argtypes = [ctypes.c_void_p]
    lib.ZSTD_initDStream.restype = ctypes.c_size_t
    lib.ZSTD_decompressStream.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_ZstdOutBuffer), ctypes.POINTER(_ZstdInBuffer),
    ]
    lib.ZSTD_decompressStream.restype = ctypes.c_size_t
    lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
    lib.ZSTD_isError.restype = ctypes.c_uint
    lib.ZSTD_getErrorName.argtypes = [ctypes.c_size_t]
    lib.ZSTD_getErrorName.restype = ctypes.c_char_p
    lib.ZSTD_freeDStream.argtypes = [ctypes.c_void_p]

    def check(code: int) -> int:
        if lib.ZSTD_isError(code):
            message = lib.ZSTD_getErrorName(code).decode("ascii", errors="replace")
            raise ValueError(f"invalid zstd session {path.name}: {message}")
        return code

    source = ctypes.create_string_buffer(compressed)
    in_buffer = _ZstdInBuffer(ctypes.cast(source, ctypes.c_void_p), len(compressed), 0)
    stream = lib.ZSTD_createDStream()
    if not stream:
        raise RuntimeError("could not allocate zstd decompressor")
    chunks: list[bytes] = []
    total = 0
    remaining = check(lib.ZSTD_initDStream(stream))
    try:
        while in_buffer.pos < in_buffer.size:
            memory = ctypes.create_string_buffer(64 * 1024)
            out_buffer = _ZstdOutBuffer(ctypes.cast(memory, ctypes.c_void_p), len(memory), 0)
            before = in_buffer.pos
            remaining = check(lib.ZSTD_decompressStream(
                stream, ctypes.byref(out_buffer), ctypes.byref(in_buffer)))
            if in_buffer.pos == before and out_buffer.pos == 0:
                raise ValueError(f"zstd decompressor made no progress: {path.name}")
            total += out_buffer.pos
            if total > MAX_SESSION_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"uncompressed session exceeds {MAX_SESSION_UNCOMPRESSED_BYTES} bytes: {path.name}")
            chunks.append(memory.raw[:out_buffer.pos])
        if remaining != 0:
            raise ValueError(f"truncated zstd session: {path.name}")
    finally:
        lib.ZSTD_freeDStream(stream)
    return b"".join(chunks)


def _session_bytes(path: Path) -> bytes:
    if path.suffix == ".zstd":
        return _decompress_zstd(path)
    return _read_limited(path, MAX_SESSION_UNCOMPRESSED_BYTES, "session")


def _safe_arguments(tool: str, arguments: Any) -> dict[str, Any]:
    suffix = tool.removeprefix(_GAME_TOOL_PREFIX)
    allowed = _ARGUMENT_FIELDS.get(suffix, ())
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return {}
    if not isinstance(arguments, dict):
        return {}
    return {key: arguments[key] for key in allowed if key in arguments}


def _classify_connection_error(text: str) -> str | None:
    normalized = text.casefold()
    if "timed out" in normalized or "timeout" in normalized or "etimedout" in normalized:
        return "timeout"
    if ("connection refused" in normalized or "econnrefused" in normalized
            or "actively refused" in normalized or "winerror 10061" in normalized):
        return "refused"
    return None


def _safe_result(message: dict[str, Any]) -> dict[str, Any] | None:
    content = message.get("content")
    texts = [item.get("text") for item in content
             if isinstance(item, dict) and isinstance(item.get("text"), str)] \
        if isinstance(content, list) else []
    parsed: Any = None
    for text in texts:
        try:
            parsed = json.loads(text)
            break
        except (json.JSONDecodeError, TypeError):
            continue
    if isinstance(parsed, dict):
        result = {key: parsed[key] for key in _RESULT_FIELDS if key in parsed}
    else:
        result = {}
    if message.get("isError"):
        error = next((text for text in texts if text.strip()), "tool call failed")
        result["error"] = error[:500]
        connection_error = _classify_connection_error(error)
        if connection_error is not None:
            result["connection_error"] = connection_error
    return result or None


def extract_session_timeline(
    sessions: list[tuple[str, Path]],
) -> dict[str, Any]:
    """Extract game-tool calls and receipts; chat message bodies are ignored."""
    timeline: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    for seat, path in sessions:
        try:
            raw = _session_bytes(path)
        except (OSError, RuntimeError, ValueError) as exc:
            diagnostics.append(_diagnostic(
                "session_read_error", str(exc), seat=seat, source=path.name,
            ))
            continue
        calls: dict[str, dict[str, Any]] = {}
        receipts: dict[str, dict[str, Any]] = {}
        for line_number, raw_record in enumerate(BytesIO(raw), start=1):
            line = raw_record.rstrip(b"\r\n")
            if not line:
                continue
            if len(line) > MAX_SESSION_LINE_BYTES:
                diagnostics.append(_diagnostic(
                    "oversized_session_record", "session record exceeded the size limit",
                    seat=seat, line=line_number,
                ))
                continue
            try:
                record = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                diagnostics.append(_diagnostic(
                    "invalid_session_record", "session record is not valid UTF-8 JSON",
                    seat=seat, line=line_number,
                ))
                continue
            if not isinstance(record, dict):
                continue
            event_type = record.get("type")
            data = record.get("data")
            if not isinstance(data, dict):
                continue
            if event_type == "tool/call":
                tool = data.get("name")
                call_id = data.get("callId")
                if isinstance(tool, str) and tool.startswith(_GAME_TOOL_PREFIX) and isinstance(call_id, str):
                    calls[call_id] = {
                        "seat": seat,
                        "source": path.name,
                        "time_ms": record.get("time"),
                        "seq": record.get("seq"),
                        "tool": tool.removeprefix(_GAME_TOOL_PREFIX),
                        "arguments": _safe_arguments(tool, data.get("arguments")),
                    }
            elif event_type == "tool/result":
                message = data.get("message")
                if isinstance(message, dict):
                    call_id = message.get("toolCallId")
                    if isinstance(call_id, str) and call_id in calls:
                        receipt = _safe_result(message)
                        if receipt is not None:
                            receipts[call_id] = receipt
        for call_id, call in calls.items():
            time_ms = call.pop("time_ms", None)
            if isinstance(time_ms, (int, float)) and not isinstance(time_ms, bool):
                try:
                    call["time"] = datetime.fromtimestamp(
                        time_ms / 1000, tz=OUTPUT_TIME_ZONE).isoformat(timespec="milliseconds")
                except (OverflowError, OSError, ValueError):
                    diagnostics.append(_diagnostic(
                        "invalid_session_time", "tool call timestamp is outside the supported range",
                        seat=seat, seq=call.get("seq"),
                    ))
            else:
                call["time"] = None
            call["time_ms"] = time_ms
            call["receipt"] = receipts.get(call_id)
            timeline.append(call)
    timeline.sort(key=lambda item: (
        item["time_ms"] if isinstance(item["time_ms"], (int, float)) else float("inf"),
        str(item["seat"]),
        item["seq"] if isinstance(item["seq"], int) else 0,
    ))
    last_frame_by_seat: dict[str, int] = {}
    for item in timeline:
        receipt = item.get("receipt")
        if not isinstance(receipt, dict):
            continue
        if receipt.get("connection_error") is not None:
            item["last_successful_frame"] = last_frame_by_seat.get(item["seat"])
        frame = receipt.get("frame")
        if isinstance(frame, int) and not isinstance(frame, bool) and not receipt.get("error"):
            last_frame_by_seat[item["seat"]] = frame
    return {"events": timeline, "diagnostics": diagnostics}


def _labelled_path(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("expected LABEL=PATH")
    label, path = value.split("=", 1)
    if not label or not path:
        raise argparse.ArgumentTypeError("expected non-empty LABEL=PATH")
    return label, Path(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    sync = subparsers.add_parser("sync", help="compare two read-only SYNC dumps")
    sync.add_argument("--left", required=True, type=_labelled_path, metavar="LABEL=PATH")
    sync.add_argument("--right", required=True, type=_labelled_path, metavar="LABEL=PATH")
    timeline = subparsers.add_parser("timeline", help="extract game-tool calls from session JSONL")
    timeline.add_argument("--session", required=True, action="append", type=_labelled_path,
                          metavar="SEAT=PATH")
    args = parser.parse_args(argv)
    try:
        if args.command == "sync":
            left_name, left_path = args.left
            right_name, right_path = args.right
            result = compare_sync_dumps(
                _read_limited(left_path, MAX_SYNC_BYTES, "SYNC dump"),
                _read_limited(right_path, MAX_SYNC_BYTES, "SYNC dump"),
                left_name=left_name, right_name=right_name,
            )
        else:
            result = extract_session_timeline(args.session)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
