import { readMapSlots } from './config-surface.ts'
import { readMapPreview, scanMaps } from './map-catalog.ts'

/** The same list drives host route registration and map request dispatch. */
export const MAP_METHODS: readonly string[] = [
  'ra2yr-config/map', 'ra2yr-config/maps', 'ra2yr-config/map-preview',
]

/** Validate browser drafts without requiring them to be saved before browsing. */
export function mapReply(method: string, payload: unknown,
                         saved: Record<string, unknown> | null): Record<string, unknown> {
  const invalid = (message: string): Record<string, unknown> => ({
    ok: false, error: { code: 'gateway/bad-request', message, details: {} },
  })
  const draft = payload as { directory?: unknown, path?: unknown } | null
  if (typeof draft !== 'object' || draft === null || Array.isArray(draft)
    || (draft.directory !== undefined && typeof draft.directory !== 'string')
    || (draft.path !== undefined && typeof draft.path !== 'string')) {
    return invalid('地图目录与路径必须是字符串')
  }
  if (method === 'ra2yr-config/map') {
    const mapFile = draft.path ?? saved?.map_file ?? ''
    if (typeof mapFile !== 'string' || (mapFile !== '' && !mapFile.startsWith('/'))) {
      return invalid('地图文件必须是绝对路径')
    }
    return { ok: true, value: readMapSlots(mapFile) }
  }
  const directory = draft.directory ?? saved?.maps_dir ?? ''
  if (typeof directory !== 'string' || !directory.startsWith('/')) {
    return invalid('请填写地图目录的绝对路径')
  }
  if (method === 'ra2yr-config/maps') return { ok: true, value: scanMaps(directory) }
  if (method !== 'ra2yr-config/map-preview') return invalid('未知地图请求')
  if (typeof draft.path !== 'string') return invalid('缺少所选地图路径')
  return { ok: true, value: readMapPreview(directory, draft.path) }
}
