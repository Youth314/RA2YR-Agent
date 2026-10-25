/**
 * Bounded pending queue for server notices.
 *
 * Kept free of harness imports so the merge and overflow rules can be tested
 * without a running agent. Notices of the same name merge into one entry and
 * keep at most {@link MAX_SAMPLES} payloads.
 *
 * @module
 */
/** How many payload samples one merged entry keeps. */
export const MAX_SAMPLES = 8;
export class PendingQueue {
    limit;
    entries = [];
    constructor(limit) {
        this.limit = limit;
        if (!Number.isInteger(limit) || limit < 1) {
            throw new Error('pending limit must be a positive integer');
        }
    }
    /** Offer one notice; overflow means the caller must deliver now. */
    push(entry) {
        const existing = this.entries.find(item => item.notice === entry.notice);
        if (existing !== undefined) {
            existing.count += entry.count;
            for (const sample of entry.samples) {
                if (existing.samples.length >= MAX_SAMPLES)
                    break;
                existing.samples.push(sample);
            }
            return 'merged';
        }
        this.entries.push(entry);
        return this.entries.length > this.limit ? 'overflow' : 'queued';
    }
    /** Remove and return every queued entry, oldest first. */
    drain() {
        return this.entries.splice(0, this.entries.length);
    }
    /** Total notices represented, counting merges. */
    get count() {
        return this.entries.reduce((total, entry) => total + entry.count, 0);
    }
    get size() {
        return this.entries.length;
    }
}
