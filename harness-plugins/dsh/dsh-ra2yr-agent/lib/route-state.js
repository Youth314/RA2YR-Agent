/** Accept only current-match notices; a new match resets the channel. */
export function advanceRoute(state, envelope) {
    let reset = false;
    if (envelope.match !== undefined && state.match !== envelope.match) {
        state.match = envelope.match;
        state.ended = false;
        reset = true;
    }
    if (envelope.match !== undefined && state.ended)
        return { accepted: false, reset };
    if (envelope.match !== undefined && envelope.notice === 'match_ended')
        state.ended = true;
    return { accepted: true, reset };
}
