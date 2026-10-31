/** Accept only current-match notices and reset epochs between match registrations. */
export function advanceRoute(state, envelope) {
    let reset = false;
    if (envelope.match !== undefined && state.match !== envelope.match) {
        state.match = envelope.match;
        state.epoch = -1;
        state.ended = false;
        reset = true;
    }
    if (envelope.match !== undefined && state.ended)
        return { accepted: false, reset };
    if (envelope.epoch !== undefined) {
        if (envelope.epoch < state.epoch)
            return { accepted: false, reset };
        if (state.epoch >= 0 && envelope.epoch > state.epoch)
            reset = true;
        state.epoch = envelope.epoch;
    }
    if (envelope.match !== undefined && envelope.notice === 'match_ended')
        state.ended = true;
    return { accepted: true, reset };
}
