/** Preserve static role lists while admitting only explicitly tagged extensions. */
export function selectTools<T extends { name: string; _meta?: Record<string, unknown> | undefined }>(
  available: readonly T[], names: readonly string[], includeExtensions: boolean,
): T[] {
  return available.filter(tool => names.length === 0 || names.includes(tool.name)
    || (includeExtensions && tool._meta?.ra2yr_extension === true))
}
