#!/usr/bin/env python3
"""Render the spawn schema as TypeScript for the settings page.

`src/ra2yr_agent/spawn_schema.py` is the single place a spawn field is declared.
The DSH plugin cannot import Python at runtime, so this script writes the same
data into `harness-plugins/dsh/dsh-ra2yr-agent/src/spawn-fields.generated.ts`.
The generated file is committed; `tests/test_spawn_fields.py` fails when it is
out of date.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent import spawn_schema as schema  # noqa: E402

TARGET = ROOT / "harness-plugins/dsh/dsh-ra2yr-agent/src/spawn-fields.generated.ts"

HEADER = """/**
 * Generated from `src/ra2yr_agent/spawn_schema.py`; do not edit by hand.
 *
 * Run `python3 scripts/gen_spawn_fields.py` after changing a field, and commit
 * the result. The host validator and the settings page both read this module.
 *
 * @module dsh-ra2yr-agent/spawn-fields.generated
 */

/** One editable spawn.ini setting. */
export interface SpawnField {
  readonly name: string
  readonly key: string
  readonly kind: 'int' | 'bool' | 'text'
  readonly default: number | boolean | string
  readonly label: string
  readonly widget: 'field' | 'slider' | 'toggle'
  readonly low?: number
  readonly high?: number
  readonly step?: number
  readonly maxLength?: number
  readonly advanced: boolean
  readonly legacy: boolean
}

/** One integer slot field. */
export interface SlotField {
  readonly name: string
  readonly label: string
  readonly low: number
  readonly high: number
}

/** One entry of the type picker: label plus the slot it stores. */
export interface SlotKind {
  readonly id: string
  readonly label: string
  readonly type: 'agent' | 'computer' | 'empty'
  readonly difficulty: number
}
"""


def _literal(value: object) -> str:
    """Render one JSON-compatible value as a TypeScript literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def render() -> str:
    """Render the generated module."""
    lines = [HEADER]
    lines.append("/** Every editable spawn.ini setting, in render order. */")
    lines.append("export const SPAWN_FIELDS: readonly SpawnField[] = [")
    for field in schema.SPAWN_FIELDS:
        parts = [f"name: {_literal(field.name)}", f"key: {_literal(field.key)}",
                 f"kind: {_literal(field.kind)}", f"default: {_literal(field.default)}",
                 f"label: {_literal(field.label)}", f"widget: {_literal(field.widget)}"]
        for name in ("low", "high", "step"):
            value = getattr(field, name)
            if value is not None:
                parts.append(f"{name}: {value}")
        if field.max_length is not None:
            parts.append(f"maxLength: {field.max_length}")
        parts.append(f"advanced: {_literal(field.advanced)}")
        parts.append(f"legacy: {_literal(field.legacy)}")
        lines.append(f"  {{ {', '.join(parts)} }},")
    lines.append("]")

    lines.append("")
    lines.append("/** Slots one match can describe, the agent included. */")
    lines.append(f"export const SPAWN_SLOTS = {schema.SPAWN_SLOTS}")
    lines.append("")
    lines.append("/** First UDP port a human seat listens on when the slot names none. */")
    lines.append(f"export const UDP_PORT_BASE = {schema.UDP_PORT_BASE}")
    lines.append("")
    lines.append("/** RA2YRCPP service port of the first seat when the config names none. */")
    lines.append(f"export const SERVICE_PORT_BASE = {schema.SERVICE_PORT_BASE}")
    lines.append("")
    lines.append("/** Integer fields inside one slot. */")
    lines.append("export const SLOT_INTS: readonly SlotField[] = [")
    for name, label, low, high in schema.SLOT_INTS:
        lines.append(f"  {{ name: {_literal(name)}, label: {_literal(label)}, "
                     f"low: {low}, high: {high} }},")
    lines.append("]")
    lines.append("")
    lines.append("/** Type picker entries, difficulty folded into the choice. */")
    lines.append("export const SLOT_KINDS: readonly SlotKind[] = [")
    for kind_id, label, slot_type, difficulty in schema.SLOT_KINDS:
        lines.append(f"  {{ id: {_literal(kind_id)}, label: {_literal(label)}, "
                     f"type: {_literal(slot_type)}, difficulty: {difficulty} }},")
    lines.append("]")
    for name, values in (("COUNTRIES", schema.COUNTRIES), ("COLORS", schema.COLORS),
                         ("TEAMS", schema.TEAMS)):
        lines.append("")
        lines.append(f"/** {name.lower()} the lobby offers, in index order. */")
        rendered = ", ".join(_literal(value) for value in values)
        lines.append(f"export const {name}: readonly string[] = [{rendered}]")
    return "\n".join(lines) + "\n"


def main() -> int:
    text = render()
    TARGET.write_text(text, encoding="utf-8")
    print(f"Wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
