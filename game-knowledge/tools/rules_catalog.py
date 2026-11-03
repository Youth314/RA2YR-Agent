#!/usr/bin/env python3
"""Extract a compact object catalog from a user-supplied YR rulesmd.ini."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TYPE_LISTS = {
    "Infantry": "InfantryTypes",
    "Ground/naval vehicles": "VehicleTypes",
    "Aircraft": "AircraftTypes",
    "Buildings": "BuildingTypes",
}
FIELDS = (
    "UIName", "Owner", "RequiredHouses", "ForbiddenHouses", "Prerequisite",
    "TechLevel", "Cost", "Strength", "Armor", "Speed", "Sight", "Primary",
    "Secondary", "ElitePrimary", "EliteSecondary", "Passengers", "Ammo",
    "DeploysInto", "UndeploysInto",
)


def parse_ini(path: Path) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        header = re.fullmatch(r"\[([^]]+)\]", line)
        if header:
            current = sections.setdefault(header.group(1), {})
            continue
        if current is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        current[key.strip()] = value.split(";", 1)[0].strip()
    return sections


def list_ids(section: dict[str, str] | None) -> list[str]:
    if section is None:
        return []
    rows: list[tuple[int, str]] = []
    for key, value in section.items():
        if key.isdecimal() and value:
            rows.append((int(key), value.split(",", 1)[0].strip()))
    return [value for _, value in sorted(rows)]


def escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def render(path: Path, sections: dict[str, dict[str, str]]) -> str:
    lines = [
        f"# Rules 对象目录：`{path.name}`",
        "",
        "此目录按输入文件登记的对象列表生成；它不证明对象在当前模式可建造，也不替代地图、客户端或补丁规则。",
        "",
        "`type_id` 和 `type_name` 是输入 rules 文件中的类型 ID 与 `Name` 原值。`UIName` 通常是字符串键，不会解码游戏 CSF 文本。国家限制、前置条件、地图对象和硬编码行为仍须结合实际环境判断。",
        "",
    ]
    for label, section_name in TYPE_LISTS.items():
        ids = list_ids(sections.get(section_name))
        lines.extend([f"## {label}（`[{section_name}]`）", ""])
        if not ids:
            lines.extend(["输入文件没有此列表，或列表为空。", ""])
            continue
        columns = ("type_id", "type_name") + FIELDS
        lines.append("| " + " | ".join(columns) + " |")
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for object_id in ids:
            row = sections.get(object_id, {})
            values = (object_id, row.get("Name", "")) + tuple(row.get(field, "") for field in FIELDS)
            lines.append("| " + " | ".join(escape_cell(v) for v in values) + " |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="从本机指定的 YR rulesmd.ini 生成只读 Markdown 类型目录。"
    )
    parser.add_argument("rules_file", type=Path, help="已确认版本的 YR rulesmd.ini")
    parser.add_argument("-o", "--output", type=Path, help="可选输出文件；省略时打印到 stdout")
    args = parser.parse_args()
    if not args.rules_file.is_file():
        parser.error(f"找不到规则文件：{args.rules_file}")
    result = render(args.rules_file, parse_ini(args.rules_file))
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        sys.stdout.write(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
