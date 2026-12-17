"""Single source of truth for the spawn.ini settings the runtime exposes.

`scripts/prepare_game.py` renders these fields, the DSH settings page edits them,
and the host validates them. The TypeScript side is generated from this module by
`scripts/gen_spawn_fields.py`, so a field is added or changed in exactly one place.

The values describe the spawner's own keys: a field's `key` is what the generated
file contains, not the JSON name the settings page uses.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KIND_INT, KIND_BOOL, KIND_TEXT = "int", "bool", "text"
#: How the settings page renders a field.
WIDGET_FIELD, WIDGET_SLIDER, WIDGET_TOGGLE = "field", "slider", "toggle"


@dataclass(frozen=True)
class SpawnField:
    """One editable spawn.ini setting."""

    name: str
    key: str
    kind: str
    default: Any
    label: str
    widget: str
    low: int | None = None
    high: int | None = None
    step: int | None = None
    max_length: int | None = None
    #: Folded behind the advanced section of the settings page.
    advanced: bool = False
    #: Superseded by the slot list; kept so older configurations still validate.
    legacy: bool = False


SPAWN_FIELDS: tuple[SpawnField, ...] = (
    SpawnField("name", "Name", KIND_TEXT, "Agent", "玩家名", WIDGET_FIELD, max_length=39),
    SpawnField("credits", "Credits", KIND_INT, 10000, "初始资金", WIDGET_SLIDER,
               low=5000, high=30000, step=1000),
    SpawnField("unit_count", "UnitCount", KIND_INT, 10, "初始单位数", WIDGET_SLIDER, low=0, high=10),
    SpawnField("game_speed", "GameSpeed", KIND_INT, 1, "游戏速度（越大越慢）", WIDGET_SLIDER,
               low=0, high=6),
    SpawnField("tech_level", "TechLevel", KIND_INT, 10, "科技等级", WIDGET_FIELD,
               low=0, high=10, advanced=True),
    SpawnField("seed", "Seed", KIND_INT, 1, "随机种子", WIDGET_FIELD,
               low=0, high=2147483647, advanced=True),
    SpawnField("short_game", "ShortGame", KIND_BOOL, True, "快速游戏", WIDGET_TOGGLE),
    SpawnField("bases", "Bases", KIND_BOOL, True, "初始基地", WIDGET_TOGGLE),
    SpawnField("mcv_redeploy", "MCVRedeploy", KIND_BOOL, True, "基地车可重部署", WIDGET_TOGGLE),
    SpawnField("build_off_ally", "BuildOffAlly", KIND_BOOL, True, "盟友基地旁建造", WIDGET_TOGGLE),
    SpawnField("crates", "Crates", KIND_BOOL, False, "箱子", WIDGET_TOGGLE),
    SpawnField("multi_engineer", "MultiEngineer", KIND_BOOL, True, "特殊工程师", WIDGET_TOGGLE),
    SpawnField("superweapons", "Superweapons", KIND_BOOL, True, "超级武器", WIDGET_TOGGLE),
    SpawnField("harvester_truce", "HarvesterTruce", KIND_BOOL, False, "矿车停战", WIDGET_TOGGLE),
    SpawnField("bridge_destroy", "BridgeDestroy", KIND_BOOL, True, "桥梁可摧毁", WIDGET_TOGGLE),
    SpawnField("allies_allowed", "AlliesAllowed", KIND_BOOL, False, "允许结盟", WIDGET_TOGGLE),
    SpawnField("color", "Color", KIND_INT, 1, "颜色", WIDGET_FIELD,
               low=0, high=8, legacy=True),
    SpawnField("ai_players", "AIPlayers", KIND_INT, 1, "电脑玩家数量", WIDGET_FIELD,
               low=0, high=7, legacy=True),
    SpawnField("ai_difficulty", "AIDifficulty", KIND_INT, 1, "电脑难度", WIDGET_FIELD,
               low=0, high=2, legacy=True),
)

#: Raw spawn.ini GameSpeed runs from 0 (fastest) to 6 (slowest); the in-game
#: speed selection is inverted, from 0 (slowest) to 6 (fastest).
GAME_SPEED_MAX = 6


def game_speed_level(raw):
    """Convert a raw spawner GameSpeed to the player-facing 0–6 speed level."""
    return GAME_SPEED_MAX - raw


#: Slots one match can describe, the agent included.
SPAWN_SLOTS = 8

#: First UDP port a human seat listens on when the slot does not name one.
UDP_PORT_BASE = 1234

#: RA2YRCPP service port of the first seat when the config does not name one.
SERVICE_PORT_BASE = 14521

#: Integer slot fields, with their inclusive ranges.
SLOT_INTS: tuple[tuple[str, str, int, int], ...] = (
    ("country", "国家", 0, 9),
    ("color", "颜色", 0, 7),
    ("team", "队伍", 0, 4),
    ("start", "起始点", 0, 65535),
    ("difficulty", "难度", 0, 2),
)

#: Slot kinds the settings page offers, with the stored slot they produce.
SLOT_KINDS: tuple[tuple[str, str, str, int], ...] = (
    ("agent", "Agent", "agent", 1),
    ("easy", "简单电脑", "computer", 2),
    ("normal", "普通电脑", "computer", 1),
    ("hard", "困难电脑", "computer", 0),
    ("empty", "空", "empty", 1),
)

#: Houses in the order the map lists them.
COUNTRIES = ("美国", "韩国", "法国", "德国", "英国", "利比亚", "伊拉克", "古巴",
             "俄罗斯", "尤里")

#: Game country IDs in the same order; a map's `[Houses]` section wins when present.
COUNTRY_IDS = ("Americans", "Alliance", "French", "Germans", "British",
               "Africans", "Arabs", "Confederation", "Russians", "YuriCountry")

#: Lobby colours, matching the game's multiplayer colour list.
COLORS = ("黄", "红", "蓝", "绿", "橙", "青", "紫", "粉")

#: Teams the lobby offers; index 0 means the slot fights alone.
TEAMS = ("无", "A", "B", "C", "D")
