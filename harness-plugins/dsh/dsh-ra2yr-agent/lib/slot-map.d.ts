/** The player fields needed when a selected map changes its available seats. */
interface SlotPosition {
    type: string;
    /** Null is the settings page's transient "not chosen yet" state. */
    start: number | null;
}
/** Unknown maps leave the draft usable; known maps must fit every active row. */
export declare function slotsMatchMap(slots: readonly SlotPosition[], waypoints: readonly number[]): boolean;
/** Explicit user action: clear overflow seats and assign the remaining map starts. */
export declare function fitSlotsToMap<T extends SlotPosition>(slots: readonly T[], waypoints: readonly number[]): T[];
export {};
