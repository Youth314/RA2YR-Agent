/**
 * One notice as the server wrote it into the notification payload.
 *
 * Kept free of harness imports so the routing fields can be tested without a
 * running host, and so the shape the server emits lives in one place.
 *
 * @module dsh-ra2yr-agent/notice
 */
/** Narrow an untrusted notification payload to an envelope. */
export function readEnvelope(params) {
    const data = params?.data;
    if (typeof data !== 'object' || data === null)
        return undefined;
    const candidate = data;
    if (typeof candidate.notice !== 'string' || candidate.notice === '')
        return undefined;
    const envelope = {
        notice: candidate.notice,
        ...(typeof candidate.frame === 'number' ? { frame: candidate.frame } : {}),
        ...(typeof candidate.urgent === 'boolean' ? { urgent: candidate.urgent } : {}),
        ...(candidate.data === undefined ? {} : { data: candidate.data }),
        ...(typeof candidate.event === 'string' && candidate.event !== ''
            ? { event: candidate.event } : {}),
        ...(typeof candidate.id === 'number' ? { id: candidate.id } : {}),
        ...(typeof candidate.interrupt === 'boolean' ? { interrupt: candidate.interrupt } : {}),
        ...(typeof candidate.subscription === 'string' && candidate.subscription !== ''
            ? { subscription: candidate.subscription } : {}),
        ...(candidate.perception === undefined ? {} : { perception: candidate.perception }),
        ...(typeof candidate.target === 'string' && candidate.target !== ''
            ? { target: candidate.target } : {}),
        ...(typeof candidate.match === 'string' && candidate.match !== ''
            ? { match: candidate.match } : {}),
    };
    return envelope;
}
