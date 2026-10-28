import { closeSync, constants, fstatSync, lstatSync, openSync, opendirSync, readSync, realpathSync } from 'node:fs';
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path';
import { readMapSlots } from './config-surface.js';
// Budgets apply to each request, including directories containing unrelated files.
const MAX_ENTRIES = 4096;
const MAX_MAPS = 256;
const MAX_MAP_BYTES = 4 * 1024 * 1024;
const MAX_SCAN_BYTES = 64 * 1024 * 1024;
const MAX_PREVIEW_BYTES = 8 * 1024 * 1024;
const PNG_SIGNATURE = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
function errorText(error) {
    return error instanceof Error ? error.message : String(error);
}
function catalogDirectory(directory) {
    if (typeof directory !== 'string' || !isAbsolute(directory) || directory.includes('\0')) {
        throw new Error('Map directory must be an absolute path');
    }
    try {
        const stat = lstatSync(directory);
        if (!stat.isDirectory() || stat.isSymbolicLink())
            throw new Error('not an ordinary directory (symlinks are not allowed)');
        return realpathSync(directory);
    }
    catch (error) {
        throw new Error(`Cannot open map directory: ${errorText(error)}`);
    }
}
function children(directory) {
    const names = [];
    const handle = opendirSync(directory);
    try {
        for (;;) {
            const entry = handle.readSync();
            if (entry === null)
                break;
            if (names.length >= MAX_ENTRIES)
                throw new Error(`Map directory exceeds ${MAX_ENTRIES} entries`);
            names.push(entry.name);
        }
    }
    finally {
        handle.closeSync();
    }
    return names.sort();
}
/** Never follow the final path component, and limit allocation even if a file grows. */
function readOrdinary(path, limit) {
    const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
        const stat = fstatSync(fd);
        if (!stat.isFile())
            throw new Error('not an ordinary file');
        if (stat.size > limit)
            throw new Error(`file exceeds ${limit} byte limit`);
        const data = Buffer.alloc(stat.size + 1);
        let count = 0;
        while (count < data.length) {
            const bytes = readSync(fd, data, count, data.length - count, null);
            if (bytes === 0)
                break;
            count += bytes;
        }
        if (count > stat.size)
            throw new Error('file changed while reading; refresh the catalog');
        return data.subarray(0, count);
    }
    finally {
        closeSync(fd);
    }
}
function decodeMap(bytes) {
    try {
        return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    }
    catch {
        // Chinese releases commonly use GBK; GB18030 also accepts those maps.
        try {
            return new TextDecoder('gb18030', { fatal: true }).decode(bytes);
        }
        catch {
            return new TextDecoder('windows-1252').decode(bytes);
        }
    }
}
function mapMetadata(path, bytes) {
    const text = decodeMap(bytes).replace(/^\uFEFF/, '');
    if (text.includes('\0'))
        throw new Error('map is not plain INI text');
    const lines = text.split('\n');
    if (lines.length > 65536)
        throw new Error('map exceeds 65536 lines');
    let section = '';
    let hasMap = false;
    let hasBasic = false;
    let name = '';
    for (const raw of lines) {
        if (raw.length > 65536)
            throw new Error('map line exceeds 65536 characters');
        const line = raw.trim();
        if (line === '' || line.startsWith(';') || line.startsWith('#'))
            continue;
        const header = /^\[([^\]]+)\]\s*(?:;.*)?$/.exec(line);
        if (header) {
            section = header[1].trim().toLowerCase();
            // Match the preparation script's required literal section spellings.
            hasMap ||= line.startsWith('[Map]');
            hasBasic ||= line.startsWith('[Basic]');
            continue;
        }
        const separator = line.indexOf('=');
        if (separator < 0)
            continue;
        const key = line.slice(0, separator).trim();
        const value = line.slice(separator + 1).trim();
        if (section === 'basic' && key.toLowerCase() === 'name')
            name = value.slice(0, 512);
        // Reject nonsensical player declarations; non-player waypoint ids are unrestricted.
        if (key.toLowerCase() === 'numberstartingpoints') {
            const number = Number.parseInt(value, 10);
            if (Number.isFinite(number) && (number < 0 || number > 256)) {
                throw new Error('map slot/waypoint index exceeds supported range 0–256');
            }
        }
    }
    if (!hasMap || !hasBasic)
        throw new Error('map requires [Map] and [Basic] INI sections');
    return { name: name || basename(path, extname(path)), ...readMapSlots(path, text) };
}
function previewPath(directory, fileName, names) {
    const stem = basename(fileName, extname(fileName));
    for (const name of names) {
        if (extname(name).toLowerCase() !== '.png' || basename(name, extname(name)) !== stem)
            continue;
        const path = join(directory, name);
        const stat = lstatSync(path);
        if (stat.isFile() && !stat.isSymbolicLink())
            return path;
    }
    return null;
}
/** Scan only immediate ordinary .map files. Bad individual files are reported, not fatal. */
export function scanMaps(directory) {
    const root = catalogDirectory(directory);
    const names = children(root);
    const maps = [];
    const warnings = [];
    let candidates = 0;
    let readBytes = 0;
    for (const fileName of names) {
        if (extname(fileName).toLowerCase() !== '.map')
            continue;
        const path = join(root, fileName);
        try {
            const stat = lstatSync(path);
            if (!stat.isFile() || stat.isSymbolicLink()) {
                warnings.push(`${fileName}: skipped non-ordinary map file (symlinks are not allowed)`);
                continue;
            }
            if (candidates >= MAX_MAPS) {
                warnings.push(`Map scan limited to ${MAX_MAPS} map files; remaining maps were not scanned`);
                break;
            }
            candidates += 1;
            if (stat.size > MAX_MAP_BYTES)
                throw new Error(`map exceeds ${MAX_MAP_BYTES} byte limit`);
            if (readBytes + stat.size > MAX_SCAN_BYTES) {
                warnings.push(`Map scan reached ${MAX_SCAN_BYTES} byte budget; remaining maps were not scanned`);
                break;
            }
            const bytes = readOrdinary(path, MAX_MAP_BYTES);
            readBytes += bytes.length;
            const metadata = mapMetadata(path, bytes);
            maps.push({ path, fileName, ...metadata, hasPreview: previewPath(root, fileName, names) !== null });
        }
        catch (error) {
            warnings.push(`${fileName}: ${errorText(error)}`);
        }
    }
    maps.sort((a, b) => a.name.localeCompare(b.name) || a.fileName.localeCompare(b.fileName));
    return { maps, warnings };
}
/** Return a PNG data URL for one valid immediate map; missing sidecars return null. */
export function readMapPreview(directory, mapPath) {
    const root = catalogDirectory(directory);
    if (typeof mapPath !== 'string' || !isAbsolute(mapPath) || mapPath.includes('\0')
        || mapPath.split(/[\\/]/).includes('..') || extname(mapPath).toLowerCase() !== '.map') {
        throw new Error('Preview requires an absolute catalog map path without traversal');
    }
    const path = resolve(mapPath);
    // Accept the configured directory spelling as well as its canonical catalog spelling.
    if (dirname(path) !== root && dirname(path) !== resolve(directory)) {
        throw new Error('Preview map must be a direct child of the map directory');
    }
    const fileName = basename(path);
    const names = children(root);
    if (!names.includes(fileName))
        throw new Error('Preview map is not in the map directory');
    try {
        mapMetadata(join(root, fileName), readOrdinary(join(root, fileName), MAX_MAP_BYTES));
        const preview = previewPath(root, fileName, names);
        if (preview === null)
            return null;
        const bytes = readOrdinary(preview, MAX_PREVIEW_BYTES);
        if (bytes.length < 33 || !bytes.subarray(0, 8).equals(PNG_SIGNATURE)
            || bytes.readUInt32BE(8) !== 13 || bytes.toString('ascii', 12, 16) !== 'IHDR') {
            throw new Error('preview is not a valid PNG (signature/IHDR)');
        }
        const width = bytes.readUInt32BE(16);
        const height = bytes.readUInt32BE(20);
        if (width === 0 || height === 0 || width > 8192 || height > 8192 || width * height > 16777216) {
            throw new Error('PNG preview dimensions exceed the supported size (8192 per side, 16M pixels)');
        }
        return `data:image/png;base64,${bytes.toString('base64')}`;
    }
    catch (error) {
        throw new Error(`Cannot read map preview: ${errorText(error)}`);
    }
}
