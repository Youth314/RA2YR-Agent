"""Lossless Westwood INI parsing for RA2/YR map files."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*(?:;.*)?$")


@dataclass(frozen=True)
class IniEntry:
    key: str
    value: str
    line: int


@dataclass(frozen=True)
class IniSection:
    name: str
    entries: tuple[IniEntry, ...]
    line: int


@dataclass(frozen=True)
class IniDocument:
    """Sections, duplicate keys and source lines, in source order."""

    sections: tuple[IniSection, ...]
    encoding: str
    preamble: tuple[tuple[int, str], ...] = ()

    def named(self, name: str) -> tuple[IniSection, ...]:
        lowered = name.lower()
        return tuple(section for section in self.sections
                     if section.name.lower() == lowered)

    def section_map(self) -> dict[str, list[tuple[str, str]]]:
        """Lower-case compatibility view for existing text helpers."""
        result: dict[str, list[tuple[str, str]]] = {}
        for section in self.sections:
            rows = result.setdefault(section.name.lower(), [])
            rows.extend((entry.key.lower(), entry.value)
                        for entry in section.entries)
        return result


def decode_map_text(raw: bytes, *, encoding: str | None = None) -> str:
    """Decode map text, using an explicit codec or the legacy fallback order."""
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    data = bytes(raw)
    if encoding is not None:
        return data.decode(encoding)
    for codec in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(codec)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _encoding_used(raw: bytes, *, encoding: str | None) -> str:
    if encoding is not None:
        raw.decode(encoding)
        return encoding
    for codec in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            raw.decode(codec)
            return codec
        except UnicodeDecodeError:
            continue
    return "latin-1"


def parse_ini(raw: bytes, *, encoding: str | None = None) -> IniDocument:
    """Read INI text without discarding unknown sections or duplicate keys."""
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    data = bytes(raw)
    text = decode_map_text(data, encoding=encoding)
    used = _encoding_used(data, encoding=encoding)
    sections: list[dict[str, object]] = []
    preamble: list[tuple[int, str]] = []
    section: dict[str, object] | None = None

    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith((";", "#")):
            continue
        match = _SECTION.match(raw_line)
        if match:
            section = {
                "name": match.group(1).strip(),
                "line": line_number,
                "entries": [],
            }
            sections.append(section)
            continue
        if "=" not in raw_line:
            if section is None:
                preamble.append((line_number, raw_line))
            continue
        key, value = raw_line.split("=", 1)
        entry = IniEntry(key=key.strip(), value=value.strip(), line=line_number)
        if section is None:
            preamble.append((line_number, raw_line))
        else:
            entries = section["entries"]
            assert isinstance(entries, list)
            entries.append(entry)

    values = tuple(IniSection(name=str(item["name"]),
                              entries=tuple(item["entries"]),
                              line=int(item["line"]))
                   for item in sections)
    return IniDocument(sections=values, encoding=used, preamble=tuple(preamble))
