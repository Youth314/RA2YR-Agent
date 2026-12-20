import { Button, Input } from '@deepseek-ai/dsh-client-ui-primitives/client'
import { useEffect, useState } from 'react'
import type { MapEntry } from '../map-types'
import type { ClientRpc } from './index'

/** Browsing is read-only; selecting a map only changes the parent's draft. */
export function MapSelector({ rpc, directory, mapPath, onDirectoryChange, onSelect }: {
  rpc: ClientRpc
  directory: string
  mapPath: string
  onDirectoryChange: (value: string) => void
  onSelect: (value: string) => void
}) {
  const [catalog, setCatalog] = useState<{ directory: string, maps: MapEntry[], warnings: string[] } | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [preview, setPreview] = useState<{ path: string, url: string | null, error: string | null } | null>(null)
  const maps = catalog?.directory === directory ? catalog.maps : []
  const selected = maps.find(map => map.path === mapPath)

  useEffect(() => {
    let active = true
    setCatalog(null)
    setError(null)
    setLoading(directory !== '')
    if (directory === '') return undefined
    const timer = setTimeout(() => {
      void rpc.call('/api', 'ra2yr-config/maps', { directory }).then((result) => {
        if (!active) return
        if (!result.ok) throw new Error(result.error.message)
        const value = result.value as { maps: MapEntry[], warnings: string[] }
        setCatalog({ directory, ...value })
      }).catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause))
      }).finally(() => { if (active) setLoading(false) })
    }, 350)
    return () => { active = false; clearTimeout(timer) }
  }, [rpc, directory, refresh])

  useEffect(() => {
    let active = true
    setPreview(null)
    if (selected === undefined || !selected.hasPreview) return undefined
    void rpc.call('/api', 'ra2yr-config/map-preview', { directory, path: selected.path }).then((result) => {
      if (!active) return
      if (!result.ok) throw new Error(result.error.message)
      setPreview({ path: mapPath, url: result.value as string | null, error: null })
    }).catch((cause: unknown) => {
      if (active) setPreview({ path: mapPath, url: null,
        error: cause instanceof Error ? cause.message : String(cause) })
    })
    return () => { active = false }
  }, [rpc, directory, mapPath, selected, refresh])

  const query = search.trim().toLocaleLowerCase()
  const filtered = maps.filter(map => `${map.name} ${map.fileName}`.toLocaleLowerCase().includes(query))
  const image = preview?.path === mapPath ? preview : null
  const labelStyle = { display: 'flex', flexDirection: 'column' as const, gap: 4, flex: '1 1 240px' }
  // A stacked label inside the vertical card must not reserve a flex basis as height.
  const stackedLabel = { display: 'flex', flexDirection: 'column' as const, gap: 4 }
  return (
    <>
      <div style={{ display: 'flex', alignItems: 'end', flexWrap: 'wrap', gap: 8 }}>
        <label style={labelStyle}>
          <span style={{ fontSize: 12, opacity: 0.65 }}>地图目录（绝对路径）</span>
          <Input value={directory} placeholder="留空则使用手工地图路径"
            onChange={event => { onDirectoryChange(event.target.value) }} />
        </label>
        <Button variant="outline" size="sm" disabled={directory === '' || loading}
          onClick={() => { setRefresh(value => value + 1) }}>刷新列表</Button>
      </div>
      <p style={{ margin: 0, fontSize: 12, opacity: 0.65 }}>只扫描目录当前层的 .map；预览使用同名 .png，不读取地图包或内嵌预览。</p>
      {error !== null && <p role="alert" style={{ margin: 0, color: '#e5484d' }}>{error}</p>}
      {catalog?.directory === directory && catalog.warnings.length > 0 && (
        <details><summary>扫描提示（{catalog.warnings.length}）</summary>
          <ul>{catalog.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
        </details>
      )}
      {directory !== '' && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
          <div style={{ flex: '1 1 250px', minWidth: 0 }}>
            <Input aria-label="搜索地图" value={search} placeholder="搜索名称或文件名"
              onChange={event => { setSearch(event.target.value) }} />
            <div role="group" aria-label="地图列表" style={{ maxHeight: 280, overflowY: 'auto', marginTop: 8 }}>
              {loading ? <p>正在扫描地图…</p> : filtered.length === 0
                ? <p style={{ opacity: 0.65 }}>{maps.length === 0 ? '没有可选地图。可在下方手工填写路径。' : '没有匹配的地图。'}</p>
                : filtered.map(map => (
                  <Button key={map.path} variant={map.path === mapPath ? 'primary' : 'ghost'} size="sm"
                    aria-pressed={map.path === mapPath} onClick={() => { onSelect(map.path) }}
                    style={{ display: 'flex', width: '100%', justifyContent: 'space-between', height: 'auto', padding: 8 }}>
                    <span style={{ minWidth: 0, textAlign: 'left', overflowWrap: 'anywhere' }}>
                      {map.name}<br /><small style={{ opacity: 0.65 }}>{map.fileName}</small>
                    </span>
                    <small style={{ flexShrink: 0 }}>{map.startingPoints > 0 ? `${map.startingPoints} 人` : '人数未知'}</small>
                  </Button>
                ))}
            </div>
          </div>
          <div style={{ flex: '1 1 250px', minWidth: 0, border: '1px solid rgba(128,128,128,0.2)', borderRadius: 8, padding: 12 }}>
            <strong>{selected?.name ?? '地图预览'}</strong>
            {image?.url != null
              ? <img src={image.url} alt={`${selected?.name ?? '地图'}预览`}
                  onError={() => { setPreview({ path: mapPath, url: null, error: 'PNG 无法显示' }) }}
                  style={{ display: 'block', width: '100%', maxHeight: 280, objectFit: 'contain', marginTop: 8 }} />
              : <p style={{ opacity: 0.65 }}>{image?.error ?? (selected === undefined
                ? '选择列表中的地图查看预览；手工路径不提供预览。'
                : selected.hasPreview && image === null ? '正在读取预览…' : '没有同名 PNG 预览。')}</p>}
            {selected !== undefined && <p style={{ fontSize: 12, opacity: 0.65 }}>
              {selected.startingPoints > 0 ? `支持 ${selected.startingPoints} 名玩家` : '未识别到出生点'}
            </p>}
          </div>
        </div>
      )}
      <label style={stackedLabel}>
        <span style={{ fontSize: 12, opacity: 0.65 }}>所选地图文件（也可手工填写绝对路径）</span>
        <Input value={mapPath} onChange={event => { onSelect(event.target.value) }} />
      </label>
    </>
  )
}
