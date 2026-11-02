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
    readonly name: string;
    readonly key: string;
    readonly kind: 'int' | 'bool' | 'text';
    readonly default: number | boolean | string;
    readonly label: string;
    readonly widget: 'field' | 'slider' | 'toggle';
    readonly low?: number;
    readonly high?: number;
    readonly step?: number;
    readonly maxLength?: number;
    readonly advanced: boolean;
    readonly legacy: boolean;
}
/** One integer slot field. */
export interface SlotField {
    readonly name: string;
    readonly label: string;
    readonly low: number;
    readonly high: number;
}
/** One entry of the type picker: label plus the slot it stores. */
export interface SlotKind {
    readonly id: string;
    readonly label: string;
    readonly type: 'agent' | 'computer' | 'empty';
    readonly difficulty: number;
}
/** Every editable spawn.ini setting, in render order. */
export declare const SPAWN_FIELDS: readonly SpawnField[];
/** Slots one match can describe, the agent included. */
export declare const SPAWN_SLOTS = 8;
/** First UDP port a human seat listens on when the slot names none. */
export declare const UDP_PORT_BASE = 1234;
/** RA2YRCPP service port of the first seat when the config names none. */
export declare const SERVICE_PORT_BASE = 14521;
/** Integer fields inside one slot. */
export declare const SLOT_INTS: readonly SlotField[];
/** Type picker entries, difficulty folded into the choice. */
export declare const SLOT_KINDS: readonly SlotKind[];
/** countries the lobby offers, in index order. */
export declare const COUNTRIES: readonly string[];
/** colors the lobby offers, in index order. */
export declare const COLORS: readonly string[];
/** teams the lobby offers, in index order. */
export declare const TEAMS: readonly string[];
