/** The player fields needed when a selected map changes its available seats. */
interface SlotPosition {
  type: string
  /** Null is the settings page's transient "not chosen yet" state. */
  start: number | null
}

/** Unknown maps leave the draft usable; known maps must fit every active row. */
export function slotsMatchMap(slots: readonly SlotPosition[], waypoints: readonly number[]): boolean {
  if (waypoints.length === 0) return true
  return slots.every((slot, index) => slot.type === 'empty'
    || (index < waypoints.length && slot.start !== null && waypoints.includes(slot.start)))
}

/** Explicit user action: clear overflow seats and assign the remaining map starts. */
export function fitSlotsToMap<T extends SlotPosition>(slots: readonly T[], waypoints: readonly number[]): T[] {
  if (waypoints.length === 0) return slots.map(slot => ({ ...slot }))
  return slots.map((slot, index) => index < waypoints.length
    ? { ...slot, start: waypoints[index]! }
    : { ...slot, type: 'empty' })
}
