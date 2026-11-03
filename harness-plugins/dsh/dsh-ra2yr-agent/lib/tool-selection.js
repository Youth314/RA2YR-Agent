/** Preserve static role lists while admitting only explicitly tagged extensions. */
export function selectTools(available, names, includeExtensions) {
    return available.filter(tool => names.length === 0 || names.includes(tool.name)
        || (includeExtensions && tool._meta?.ra2yr_extension === true));
}
