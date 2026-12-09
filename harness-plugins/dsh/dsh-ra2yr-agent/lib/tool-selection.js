/** Preserve static tool lists while an empty list publishes everything. */
export function selectTools(available, names) {
    return available.filter(tool => names.length === 0 || names.includes(tool.name));
}
