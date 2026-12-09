/** Preserve static tool lists while an empty list publishes everything. */
export function selectTools<T extends { name: string }>(
  available: readonly T[], names: readonly string[],
): T[] {
  return available.filter(tool => names.length === 0 || names.includes(tool.name))
}
