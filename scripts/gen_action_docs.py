#!/usr/bin/env python3
"""Render the Action catalog from the code, so the list cannot drift.

Usage:
    python3 scripts/gen_action_docs.py           # rewrite docs/actions/catalog.md
    python3 scripts/gen_action_docs.py --check   # exit 1 when the file is stale
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.actions import ACTIONS  # noqa: E402

OUTPUT = ROOT / "docs/actions/catalog.md"


def _type_label(schema: dict) -> str:
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = " | ".join(str(item) for item in kind)
    if kind is None and "enum" in schema:
        kind = "enum"
    if kind is None and "oneOf" in schema:
        kind = "oneOf"
    return str(kind or "any")


def _parameters(action) -> str:
    if not action.input_schema:
        return "—"
    properties = action.input_schema.get("properties") or {}
    required = set(action.input_schema.get("required") or ())
    if not properties:
        return "无"
    rows = []
    for name, schema in properties.items():
        parts = [_type_label(schema)]
        if name in required:
            parts.append("必填")
        elif "default" in schema:
            parts.append(f"默认 {schema['default']!r}".replace("'", "`"))
        row = f"`{name}`（{_escape(', '.join(parts))}）"
        if schema.get("description"):
            row += "：" + _escape(schema["description"])
        rows.append(row)
    return "<br>".join(rows)


def _escape(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def render() -> str:
    tools = [action for action in ACTIONS if action.exposes_tool]
    handlers = [action for action in ACTIONS if action.handles_events]
    lines = [
        "# Action 目录",
        "",
        "> 本文件由 `scripts/gen_action_docs.py` 从 `src/ra2yr_agent/actions/` 生成，请勿手工编辑。",
        f"> 当前共 {len(ACTIONS)} 个 Action：{len(tools)} 个工具、{len(handlers)} 个事件处理器。",
        "",
        "## 工具",
        "",
        "出现在 `tools/list`，可经 `tools/call` 调用。" if tools else "当前没有工具型 Action。",
        "",
    ]
    if tools:
        lines += ["| 名称 | 说明 | 参数 |", "| --- | --- | --- |"]
        lines += [f"| `{a.name}` | {_escape(a.description)} | {_parameters(a)} |" for a in tools]
        lines.append("")
    lines += ["## 事件处理器", ""]
    lines.append("不进入 `tools/list`，也经 `tools/call` 调用时会返回 unknown tool。"
                 if handlers else "当前没有事件处理器。")
    lines.append("")
    if handlers:
        lines += ["| 名称 | 说明 | 订阅的事件 |", "| --- | --- | --- |"]
        lines += [
            f"| `{a.name}` | {_escape(a.description)} | "
            + "<br>".join(f"`{event}`" for event in a.events) + " |"
            for a in handlers
        ]
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Fail when the committed catalog differs from the code")
    args = parser.parse_args()
    rendered = render()
    if args.check:
        if not OUTPUT.is_file():
            print(f"Missing generated catalog: {OUTPUT}", file=sys.stderr)
            return 1
        if OUTPUT.read_text(encoding="utf-8") != rendered:
            print("docs/actions/catalog.md is stale; run python3 scripts/gen_action_docs.py",
                  file=sys.stderr)
            return 1
        print("PASS: Action catalog matches the code")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(rendered, encoding="utf-8")
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
