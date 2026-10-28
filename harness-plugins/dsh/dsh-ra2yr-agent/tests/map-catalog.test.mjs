import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, openSync, closeSync, ftruncateSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

// The source mode permits focused tests without touching shared build artifacts.
const { scanMaps, readMapPreview } = await import(process.env.RA2YR_MAP_CATALOG_SOURCE
  ? '../src/map-catalog.ts' : '../lib/map-catalog.js')

function scratch(t) {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-map-catalog-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  return root
}
const ini = (name = 'Test map') => `[Map]\nSize=0,0,20,20\n[Basic]\nName=${name}\nNumberStartingPoints=4\n[Waypoints]\n0=100\n1=200\n3=300\n`
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64')
const sparseFile = (path, size) => {
  const fd = openSync(path, 'w')
  try { ftruncateSync(fd, size) } finally { closeSync(fd) }
}

test('scans immediate case-insensitive maps, slots, UTF-8 BOM and fallback names', t => {
  const root = scratch(t)
  writeFileSync(join(root, 'b.MAP'), `\uFEFF${ini('中文地图')}`)
  writeFileSync(join(root, 'a.map'), ini(''))
  writeFileSync(join(root, 'ignore.txt'), ini())
  mkdirSync(join(root, 'nested'))
  writeFileSync(join(root, 'nested', 'hidden.map'), ini())
  mkdirSync(join(root, 'directory.map'))
  const result = scanMaps(root)
  assert.equal(result.maps.length, 2)
  assert.ok(result.warnings.some(warning => warning.includes('directory.map')))
  const entry = result.maps.find(map => map.fileName === 'b.MAP')
  assert.deepEqual(entry, {
    path: join(root, 'b.MAP'), fileName: 'b.MAP', name: '中文地图',
    startingPoints: 3, waypoints: [0, 1, 3], hasPreview: false,
  })
  assert.equal(result.maps.find(map => map.fileName === 'a.map').name, 'a')
})

test('legacy Western ANSI names are decoded when UTF-8 is invalid', t => {
  const root = scratch(t)
  writeFileSync(join(root, 'legacy.map'), Buffer.from(ini('Café'), 'latin1'))
  assert.equal(scanMaps(root).maps[0].name, 'Café')
})

test('legacy GBK Chinese names are decoded when UTF-8 is invalid', t => {
  const root = scratch(t)
  const bytes = Buffer.concat([Buffer.from('[Map]\n[Basic]\nName='), Buffer.from([0xb5, 0xd8, 0xcd, 0xbc]), Buffer.from('\n')])
  writeFileSync(join(root, 'gbk.map'), bytes)
  assert.equal(scanMaps(root).maps[0].name, '地图')
})

test('bad maps produce warnings, including binary, missing sections and unsafe slots', t => {
  const root = scratch(t)
  writeFileSync(join(root, 'binary.map'), Buffer.from([0, 1, 2, 3]))
  writeFileSync(join(root, 'missing.map'), '[Basic]\nName=Not a map\n')
  writeFileSync(join(root, 'huge-slots.map'), ini().replace('NumberStartingPoints=4', 'NumberStartingPoints=999999999'))
  sparseFile(join(root, 'oversize.map'), 4 * 1024 * 1024 + 1)
  writeFileSync(join(root, 'valid.map'), ini())
  const result = scanMaps(root)
  assert.equal(result.maps.length, 1)
  assert.equal(result.warnings.length, 4)
  assert.ok(result.warnings.some(warning => /byte limit/.test(warning)))
  assert.ok(result.warnings.some(warning => /supported range/.test(warning)))
})

test('catalog accepts only section spellings the preparation script can consume', t => {
  const root = scratch(t)
  writeFileSync(join(root, 'lower.map'), ini().replace('[Map]', '[map]'))
  writeFileSync(join(root, 'spaced.map'), ini().replace('[Basic]', '[ Basic ]'))
  writeFileSync(join(root, 'valid.map'), ini() + '999=0\n')
  const result = scanMaps(root)
  assert.deepEqual(result.maps.map(map => map.fileName), ['valid.map'])
  assert.equal(result.warnings.length, 2)
})

test('directories must exist, be ordinary and be absolute', t => {
  const root = scratch(t)
  assert.throws(() => scanMaps('relative'), /absolute/)
  assert.throws(() => scanMaps(join(root, 'absent')), /Cannot open map directory/)
  writeFileSync(join(root, 'file'), '')
  assert.throws(() => scanMaps(join(root, 'file')), /ordinary directory/)
  symlinkSync(root, join(root, 'alias'))
  assert.throws(() => scanMaps(join(root, 'alias')), /symlinks/)
})

test('PNG is loaded on demand with case-insensitive extension and same stem', t => {
  const root = scratch(t)
  const path = join(root, 'selected.map')
  writeFileSync(path, ini())
  assert.equal(readMapPreview(root, path), null)
  writeFileSync(join(root, 'selected.PNG'), png)
  assert.equal(scanMaps(root).maps[0].hasPreview, true)
  assert.equal(readMapPreview(root, path), `data:image/png;base64,${png.toString('base64')}`)
})

test('invalid, truncated, oversized and excessive-dimension previews fail clearly', t => {
  const root = scratch(t)
  const path = join(root, 'selected.map')
  const preview = join(root, 'selected.png')
  writeFileSync(path, ini())
  for (const invalid of [Buffer.from('not a PNG'), png.subarray(0, 8)]) {
    writeFileSync(preview, invalid)
    assert.throws(() => readMapPreview(root, path), /valid PNG/)
  }
  sparseFile(preview, 8 * 1024 * 1024 + 1)
  assert.throws(() => readMapPreview(root, path), /byte limit/)
  const dimensions = Buffer.from(png)
  dimensions.writeUInt32BE(100000, 16)
  writeFileSync(preview, dimensions)
  assert.throws(() => readMapPreview(root, path), /dimensions/)
})

test('preview rejects traversal, other directories, arbitrary PNGs and invalid maps', t => {
  const root = scratch(t)
  const maps = join(root, 'maps')
  mkdirSync(maps)
  writeFileSync(join(maps, 'selected.map'), ini())
  writeFileSync(join(maps, 'selected.png'), png)
  writeFileSync(join(maps, 'invalid.map'), '[Basic]\nName=invalid')
  for (const path of [
    'selected.map', join(root, 'outside.map'), join(maps, 'selected.png'),
    `${maps}/../maps/selected.map`, join(maps, 'nested', 'selected.map'),
  ]) assert.throws(() => readMapPreview(maps, path), /absolute|direct child|traversal/)
  assert.throws(() => readMapPreview(maps, join(maps, 'invalid.map')), /requires \[Map\]/)
  assert.throws(() => readMapPreview(maps, join(maps, 'missing.map')), /not in the map directory/)
})

test('symlink maps and PNGs cannot escape the map directory', t => {
  const root = scratch(t)
  const maps = join(root, 'maps')
  mkdirSync(maps)
  writeFileSync(join(root, 'outside.map'), ini())
  writeFileSync(join(root, 'outside.png'), png)
  symlinkSync(join(root, 'outside.map'), join(maps, 'linked.map'))
  assert.equal(scanMaps(maps).maps.length, 0)
  assert.throws(() => readMapPreview(maps, join(maps, 'linked.map')), /Cannot read map preview/)
  writeFileSync(join(maps, 'selected.map'), ini())
  symlinkSync(join(root, 'outside.png'), join(maps, 'selected.png'))
  assert.equal(scanMaps(maps).maps[0].hasPreview, false)
  assert.equal(readMapPreview(maps, join(maps, 'selected.map')), null)
})

test('entry and candidate budgets bound scans with clear diagnostics', t => {
  const root = scratch(t)
  for (let index = 0; index < 257; index += 1) writeFileSync(join(root, `${index}.map`), ini())
  const result = scanMaps(root)
  assert.equal(result.maps.length, 256)
  assert.ok(result.warnings.some(warning => warning.includes('limited to 256')))
  for (let index = 0; index < 3840; index += 1) writeFileSync(join(root, `${index}.txt`), '')
  assert.throws(() => scanMaps(root), /exceeds 4096 entries/)
})
