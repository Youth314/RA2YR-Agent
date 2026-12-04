/** Unknown maps leave the draft usable; known maps must fit every active row. */
export function slotsMatchMap(slots, waypoints) {
    if (waypoints.length === 0)
        return true;
    return slots.every((slot, index) => slot.type === 'empty'
        || (index < waypoints.length && slot.start !== null && waypoints.includes(slot.start)));
}
/** Explicit user action: clear overflow seats and assign the remaining map starts. */
export function fitSlotsToMap(slots, waypoints) {
    if (waypoints.length === 0)
        return slots.map(slot => ({ ...slot }));
    return slots.map((slot, index) => index < waypoints.length
        ? { ...slot, start: waypoints[index] }
        : { ...slot, type: 'empty' });
}
