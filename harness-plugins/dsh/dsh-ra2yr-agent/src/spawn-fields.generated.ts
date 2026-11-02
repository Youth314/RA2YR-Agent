/**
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

/** Every editable spawn.ini setting, in render order. */
export const SPAWN_FIELDS: readonly SpawnField[] = [
  { name: "name", key: "Name", kind: "text", default: "Agent", label: "玩家名", widget: "field", maxLength: 39, advanced: false, legacy: false },
  { name: "credits", key: "Credits", kind: "int", default: 10000, label: "初始资金", widget: "slider", low: 5000, high: 30000, step: 1000, advanced: false, legacy: false },
  { name: "unit_count", key: "UnitCount", kind: "int", default: 10, label: "初始单位数", widget: "slider", low: 0, high: 10, advanced: false, legacy: false },
  { name: "game_speed", key: "GameSpeed", kind: "int", default: 1, label: "游戏速度（越大越慢）", widget: "slider", low: 0, high: 6, advanced: false, legacy: false },
  { name: "tech_level", key: "TechLevel", kind: "int", default: 10, label: "科技等级", widget: "field", low: 0, high: 10, advanced: true, legacy: false },
  { name: "seed", key: "Seed", kind: "int", default: 1, label: "随机种子", widget: "field", low: 0, high: 2147483647, advanced: true, legacy: false },
  { name: "short_game", key: "ShortGame", kind: "bool", default: true, label: "快速游戏", widget: "toggle", advanced: false, legacy: false },
  { name: "bases", key: "Bases", kind: "bool", default: true, label: "初始基地", widget: "toggle", advanced: false, legacy: false },
  { name: "mcv_redeploy", key: "MCVRedeploy", kind: "bool", default: true, label: "基地车可重部署", widget: "toggle", advanced: false, legacy: false },
  { name: "build_off_ally", key: "BuildOffAlly", kind: "bool", default: true, label: "盟友基地旁建造", widget: "toggle", advanced: false, legacy: false },
  { name: "crates", key: "Crates", kind: "bool", default: false, label: "箱子", widget: "toggle", advanced: false, legacy: false },
  { name: "multi_engineer", key: "MultiEngineer", kind: "bool", default: true, label: "特殊工程师", widget: "toggle", advanced: false, legacy: false },
  { name: "superweapons", key: "Superweapons", kind: "bool", default: true, label: "超级武器", widget: "toggle", advanced: false, legacy: false },
  { name: "harvester_truce", key: "HarvesterTruce", kind: "bool", default: false, label: "矿车停战", widget: "toggle", advanced: false, legacy: false },
  { name: "bridge_destroy", key: "BridgeDestroy", kind: "bool", default: true, label: "桥梁可摧毁", widget: "toggle", advanced: false, legacy: false },
  { name: "allies_allowed", key: "AlliesAllowed", kind: "bool", default: false, label: "允许结盟", widget: "toggle", advanced: false, legacy: false },
  { name: "color", key: "Color", kind: "int", default: 1, label: "颜色", widget: "field", low: 0, high: 8, advanced: false, legacy: true },
  { name: "ai_players", key: "AIPlayers", kind: "int", default: 1, label: "电脑玩家数量", widget: "field", low: 0, high: 7, advanced: false, legacy: true },
  { name: "ai_difficulty", key: "AIDifficulty", kind: "int", default: 1, label: "电脑难度", widget: "field", low: 0, high: 2, advanced: false, legacy: true },
]

/** Slots one match can describe, the agent included. */
export const SPAWN_SLOTS = 8

/** First UDP port a human seat listens on when the slot names none. */
export const UDP_PORT_BASE = 1234

/** RA2YRCPP service port of the first seat when the config names none. */
export const SERVICE_PORT_BASE = 14521

/** Integer fields inside one slot. */
export const SLOT_INTS: readonly SlotField[] = [
  { name: "country", label: "国家", low: 0, high: 9 },
  { name: "color", label: "颜色", low: 0, high: 7 },
  { name: "team", label: "队伍", low: 0, high: 4 },
  { name: "start", label: "起始点", low: 0, high: 65535 },
  { name: "difficulty", label: "难度", low: 0, high: 2 },
]

/** Type picker entries, difficulty folded into the choice. */
export const SLOT_KINDS: readonly SlotKind[] = [
  { id: "agent", label: "Agent", type: "agent", difficulty: 1 },
  { id: "easy", label: "简单电脑", type: "computer", difficulty: 2 },
  { id: "normal", label: "普通电脑", type: "computer", difficulty: 1 },
  { id: "hard", label: "困难电脑", type: "computer", difficulty: 0 },
  { id: "empty", label: "空", type: "empty", difficulty: 1 },
]

/** countries the lobby offers, in index order. */
export const COUNTRIES: readonly string[] = ["美国", "韩国", "法国", "德国", "英国", "利比亚", "伊拉克", "古巴", "俄罗斯", "尤里"]

/** colors the lobby offers, in index order. */
export const COLORS: readonly string[] = ["黄", "红", "蓝", "绿", "橙", "青", "紫", "粉"]

/** teams the lobby offers, in index order. */
export const TEAMS: readonly string[] = ["无", "A", "B", "C", "D"]
