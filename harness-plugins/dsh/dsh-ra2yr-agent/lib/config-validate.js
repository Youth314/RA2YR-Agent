/**
 * Structural validation for `config/game-runtime.local.json`.
 *
 * This mirrors only the shape rules the Python preparation step owns: types,
 * enumerations, ranges and unknown keys. It deliberately does NOT check that a
 * path exists, that an archive matches its pinned digest, or that two paths are
 * disjoint — `scripts/prepare_game.py` is authoritative for those, and copies
 * here would drift. Every rule below cites the Python function it mirrors.
 *
 * @module dsh-ra2yr-agent/config-validate
 */
import { SERVICE_PORT_BASE, SLOT_INTS, SLOT_KINDS, SPAWN_FIELDS, SPAWN_SLOTS, UDP_PORT_BASE } from "./spawn-fields.generated.js";
/** Required top-level keys; preparation refuses a file without all of them. */
export const REQUIRED_KEYS = [
    'source_dir',
    'target_dir',
    'spawner_archive',
    'map_file',
    'artifacts_dir',
    'windows_python',
];
/** Optional top-level keys. */
export const OPTIONAL_KEYS = ['display', 'spawn', 'maps_dir', 'port', 'seat', 'instances',
    'instances_root', 'cpu_affinity'];
/** Required keys of a whole-match document; `target_dir` lives in `instances`. */
export const MATCH_REQUIRED_KEYS = REQUIRED_KEYS.filter(key => key !== 'target_dir');
/** The authoritative field list, generated from the Python schema. */
const SPAWN_INT = Object.fromEntries(SPAWN_FIELDS.filter(field => field.kind === 'int')
    .map(field => [field.name, [field.low ?? 0, field.high ?? 0]]));
const SPAWN_BOOL = SPAWN_FIELDS
    .filter(field => field.kind === 'bool').map(field => field.name);
const SPAWN_TEXT = Object.fromEntries(SPAWN_FIELDS.filter(field => field.kind === 'text')
    .map(field => [field.name, field.maxLength ?? 0]));
/** `game_display.settings` field sets, per backend. */
const DISPLAY_SOURCE_KEYS = new Set(['backend']);
const DISPLAY_DRAW_KEYS = new Set([
    'backend', 'archive', 'width', 'height', 'window_width', 'window_height',
    'windowed', 'border', 'resizable',
]);
const DISPLAY_INT = {
    width: [640, 8192],
    height: [480, 8192],
    window_width: [320, 8192],
    window_height: [320, 8192],
};
const DISPLAY_BOOL = ['windowed', 'border', 'resizable'];
const isPlainObject = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);
/** `type(x) is int` in Python: reject booleans and fractions. */
const isInteger = (value) => typeof value === 'number' && Number.isInteger(value);
const isAbsolute = (value) => value.startsWith('/');
/** Validate the `display` block; `game_display.settings`. */
function checkDisplay(value, issues) {
    if (!isPlainObject(value)) {
        issues.push({ path: 'display', code: 'type', severity: 'error', message: 'display 必须是对象' });
        return;
    }
    const backend = value.backend ?? 'source';
    if (backend !== 'source' && backend !== 'cnc-ddraw') {
        issues.push({
            path: 'display.backend', code: 'enum', severity: 'error',
            message: 'display.backend 只能是 source 或 cnc-ddraw',
        });
        return;
    }
    const allowed = backend === 'source' ? DISPLAY_SOURCE_KEYS : DISPLAY_DRAW_KEYS;
    for (const key of Object.keys(value)) {
        if (!allowed.has(key)) {
            issues.push({
                path: `display.${key}`, code: 'unknown-key', severity: 'error',
                message: backend === 'source'
                    ? 'display.backend=source 时只能设置 backend'
                    : `display 不支持字段 ${key}`,
            });
        }
    }
    if (backend === 'source')
        return;
    // The release archive is optional and no longer deployed: the DLL comes from
    // the patched vendor build. A configured path is still validated.
    const archive = value.archive;
    if (archive !== undefined && archive !== null && archive !== ''
        && (typeof archive !== 'string' || !isAbsolute(archive))) {
        issues.push({
            path: 'display.archive', code: 'not-absolute', severity: 'error',
            message: 'display.archive 必须是绝对路径',
        });
    }
    for (const [key, [low, high]] of Object.entries(DISPLAY_INT)) {
        const number = value[key];
        if (number === undefined)
            continue;
        if (!isInteger(number) || number < low || number > high) {
            issues.push({
                path: `display.${key}`, code: 'range', severity: 'error',
                message: `display.${key} 必须是 ${low} 到 ${high} 之间的整数`,
            });
        }
    }
    for (const key of DISPLAY_BOOL) {
        const flag = value[key];
        if (flag !== undefined && typeof flag !== 'boolean') {
            issues.push({
                path: `display.${key}`, code: 'type', severity: 'error',
                message: `display.${key} 必须是布尔值`,
            });
        }
    }
}
/** Slot limits, generated from the Python schema. */
const SLOT_RANGES = Object.fromEntries(SLOT_INTS.map(field => [field.name, [field.low, field.high]]));
const SLOT_TYPE_IDS = SLOT_KINDS
    .map(kind => kind.type).filter((type, index, all) => all.indexOf(type) === index);
const MAX_SLOTS = SPAWN_SLOTS;
/** Validate the explicit slot list; `prepare_game.spawn_players`. */
function checkPlayers(value, issues) {
    if (!Array.isArray(value)) {
        issues.push({
            path: 'spawn.players', code: 'type', severity: 'error',
            message: 'spawn.players 必须是数组',
        });
        return;
    }
    if (value.length === 0 || value.length > MAX_SLOTS) {
        issues.push({
            path: 'spawn.players', code: 'count', severity: 'error',
            message: `spawn.players 需要 1 到 ${MAX_SLOTS} 个槽位`,
        });
    }
    const seen = {
        color: new Map(), start: new Map(),
    };
    let agents = 0;
    value.forEach((entry, index) => {
        const at = `spawn.players[${index}]`;
        if (!isPlainObject(entry)) {
            issues.push({ path: at, code: 'type', severity: 'error', message: `${at} 必须是对象` });
            return;
        }
        for (const key of Object.keys(entry)) {
            if (key !== 'type' && key !== 'name' && key !== 'udp_port' && !(key in SLOT_RANGES)) {
                issues.push({
                    path: `${at}.${key}`, code: 'unknown-key', severity: 'error',
                    message: `${at} 不支持字段 ${key}`,
                });
            }
        }
        const kind = entry.type ?? 'computer';
        if (typeof kind !== 'string' || !SLOT_TYPE_IDS.includes(kind)) {
            issues.push({
                path: `${at}.type`, code: 'value', severity: 'error',
                message: `${at}.type 只能是 ${SLOT_TYPE_IDS.join(' / ')}`,
            });
            return;
        }
        if (kind === 'agent')
            agents += 1;
        for (const [key, [low, high]] of Object.entries(SLOT_RANGES)) {
            const number = entry[key];
            if (number === undefined)
                continue;
            if (!isInteger(number)) {
                issues.push({
                    path: `${at}.${key}`, code: 'type', severity: 'error',
                    message: `${at}.${key} 必须是整数`,
                });
            }
            else if (number < low || number > high) {
                issues.push({
                    path: `${at}.${key}`, code: 'range', severity: 'error',
                    message: `${at}.${key} 必须在 ${low} 到 ${high} 之间`,
                });
            }
        }
        if (entry.name !== undefined) {
            const label = entry.name;
            if (typeof label !== 'string' || label.trim() === '') {
                issues.push({
                    path: `${at}.name`, code: 'type', severity: 'error',
                    message: `${at}.name 必须是非空字符串`,
                });
            }
            else if (label.length > 39) {
                issues.push({
                    path: `${at}.name`, code: 'length', severity: 'error',
                    message: `${at}.name 最多 39 个字符`,
                });
            }
            else if (label.includes('\n') || label.includes('\r')) {
                issues.push({
                    path: `${at}.name`, code: 'newline', severity: 'error',
                    message: `${at}.name 必须是单行`,
                });
            }
        }
        if (entry.udp_port !== undefined) {
            const port = entry.udp_port;
            if (!isInteger(port) || port < 1 || port > 65535) {
                issues.push({
                    path: `${at}.udp_port`, code: 'type', severity: 'error',
                    message: `${at}.udp_port 必须是 1 到 65535 的整数`,
                });
            }
        }
        if (kind === 'empty')
            return;
        for (const name of ['color', 'start']) {
            const raw = entry[name];
            // The preparation step defaults a missing value before checking uniqueness.
            const effective = isInteger(raw) ? raw : 0;
            const holder = seen[name].get(effective);
            if (holder !== undefined) {
                issues.push({
                    path: `${at}.${name}`, code: 'duplicate', severity: 'error',
                    message: `${at}.${name} 与 spawn.players[${holder}] 重复`,
                });
            }
            else {
                seen[name].set(effective, index);
            }
        }
    });
    // `prepare_game.seat_port` falls back to the base port plus the seat index,
    // so an explicit value can collide with another seat's default.
    let seat = 0;
    const ports = new Map();
    value.forEach((entry, index) => {
        if (!isPlainObject(entry) || (entry.type ?? 'computer') !== 'agent')
            return;
        const explicit = entry.udp_port;
        const port = isInteger(explicit) ? explicit : UDP_PORT_BASE + seat;
        seat += 1;
        const holder = ports.get(port);
        if (holder !== undefined) {
            issues.push({
                path: `spawn.players[${index}].udp_port`, code: 'duplicate', severity: 'error',
                message: `UDP 端口 ${port} 与 spawn.players[${holder}] 重复`,
            });
        }
        else {
            ports.set(port, index);
        }
    });
    if (agents === 0) {
        issues.push({
            path: 'spawn.players', code: 'count', severity: 'error',
            message: 'spawn.players 至少要有一个 agent 槽位',
        });
    }
}
/** How many agent slots the spawn block describes (one when it is implicit). */
function agentCount(spawn) {
    if (!isPlainObject(spawn) || !Array.isArray(spawn.players))
        return 1;
    return spawn.players.filter(entry => isPlainObject(entry) && (entry.type ?? 'computer') === 'agent')
        .length;
}
/** Validate the whole-match `instances` list; `prepare_game.instance_configs`. */
function checkInstances(value, issues, agents, basePort) {
    if (!Array.isArray(value)) {
        issues.push({
            path: 'instances', code: 'type', severity: 'error', message: 'instances 必须是数组',
        });
        return;
    }
    if (value.length === 0 || value.length > MAX_SLOTS) {
        issues.push({
            path: 'instances', code: 'count', severity: 'error',
            message: `instances 需要 1 到 ${MAX_SLOTS} 个条目`,
        });
    }
    const seen = new Set();
    value.forEach((entry, index) => {
        const at = `instances[${index}]`;
        if (!isPlainObject(entry)) {
            issues.push({ path: at, code: 'type', severity: 'error', message: `${at} 必须是对象` });
            return;
        }
        for (const key of Object.keys(entry)) {
            if (key !== 'target_dir' && key !== 'port') {
                issues.push({
                    path: `${at}.${key}`, code: 'unknown-key', severity: 'error',
                    message: `${at} 不支持字段 ${key}`,
                });
            }
        }
        const directory = entry.target_dir;
        if (typeof directory !== 'string' || directory === '') {
            issues.push({
                path: `${at}.target_dir`, code: 'required', severity: 'error',
                message: `${at}.target_dir 尚未填写`,
            });
        }
        else if (!isAbsolute(directory)) {
            issues.push({
                path: `${at}.target_dir`, code: 'not-absolute', severity: 'error',
                message: `${at}.target_dir 必须是绝对路径`,
            });
        }
        else if (seen.has(directory)) {
            issues.push({
                path: `${at}.target_dir`, code: 'duplicate', severity: 'error',
                message: `${at}.target_dir 与前面的条目重复`,
            });
        }
        else {
            seen.add(directory);
        }
        const port = entry.port;
        if (port !== undefined && (!isInteger(port) || port < 1 || port > 65535)) {
            issues.push({
                path: `${at}.port`, code: 'type', severity: 'error',
                message: `${at}.port 必须是 1 到 65535 的整数`,
            });
        }
    });
    // `match_instances` derives a missing port from the base and refuses a
    // duplicate or an out-of-range result.
    const base = isInteger(basePort) ? basePort : SERVICE_PORT_BASE;
    const ports = new Map();
    value.forEach((entry, index) => {
        if (!isPlainObject(entry))
            return;
        const explicit = entry.port;
        if (explicit !== undefined && !(isInteger(explicit) && explicit >= 1 && explicit <= 65535))
            return;
        const port = explicit === undefined ? base + index : explicit;
        if (port < 1 || port > 65535) {
            issues.push({
                path: `instances[${index}].port`, code: 'range', severity: 'error',
                message: `按基址推导的服务端口 ${port} 超出 1–65535`,
            });
            return;
        }
        const holder = ports.get(port);
        if (holder !== undefined) {
            issues.push({
                path: `instances[${index}].port`, code: 'duplicate', severity: 'error',
                message: `服务端口 ${port} 与 instances[${holder}] 重复`,
            });
        }
        else {
            ports.set(port, index);
        }
    });
    if (value.length !== agents) {
        issues.push({
            path: 'instances', code: 'count', severity: 'error',
            message: `instances 有 ${value.length} 个目录，但席位表有 ${agents} 个 agent；两者必须一一对应`,
        });
    }
}
/** Validate the `spawn` block; `prepare_game.spawn_settings`. */
function checkSpawn(value, issues) {
    if (!isPlainObject(value)) {
        issues.push({ path: 'spawn', code: 'type', severity: 'error', message: 'spawn 必须是对象' });
        return;
    }
    const known = new Set([...Object.keys(SPAWN_INT), ...SPAWN_BOOL,
        ...Object.keys(SPAWN_TEXT), 'players']);
    for (const key of Object.keys(value)) {
        if (!known.has(key)) {
            issues.push({
                path: `spawn.${key}`, code: 'unknown-key', severity: 'error',
                message: `spawn 不支持字段 ${key}`,
            });
        }
    }
    for (const [key, [low, high]] of Object.entries(SPAWN_INT)) {
        const number = value[key];
        if (number === undefined)
            continue;
        if (!isInteger(number)) {
            issues.push({
                path: `spawn.${key}`, code: 'type', severity: 'error',
                message: `spawn.${key} 必须是整数`,
            });
        }
        else if (number < low || number > high) {
            issues.push({
                path: `spawn.${key}`, code: 'range', severity: 'error',
                message: `spawn.${key} 必须在 ${low} 到 ${high} 之间`,
            });
        }
    }
    for (const key of SPAWN_BOOL) {
        const flag = value[key];
        if (flag !== undefined && typeof flag !== 'boolean') {
            issues.push({
                path: `spawn.${key}`, code: 'type', severity: 'error',
                message: `spawn.${key} 必须是布尔值，不要写成 1 或 "On"`,
            });
        }
    }
    if (value.players !== undefined)
        checkPlayers(value.players, issues);
    for (const [key, limit] of Object.entries(SPAWN_TEXT)) {
        const text = value[key];
        if (text === undefined)
            continue;
        if (typeof text !== 'string' || text.trim() === '') {
            issues.push({
                path: `spawn.${key}`, code: 'type', severity: 'error',
                message: `spawn.${key} 必须是非空字符串`,
            });
        }
        else if (text.length > limit) {
            issues.push({
                path: `spawn.${key}`, code: 'length', severity: 'error',
                message: `spawn.${key} 最多 ${limit} 个字符`,
            });
        }
        else if (text.includes('\n') || text.includes('\r')) {
            issues.push({
                path: `spawn.${key}`, code: 'newline', severity: 'error',
                message: `spawn.${key} 必须是单行`,
            });
        }
    }
}
/** Validate the optional `cpu_affinity` block; mirrors `runtime.affinity.settings`. */
function checkCpuAffinity(value, issues) {
    if (!isPlainObject(value)) {
        issues.push({ path: 'cpu_affinity', code: 'type', severity: 'error', message: 'cpu_affinity 必须是对象' });
        return;
    }
    for (const key of Object.keys(value)) {
        if (key !== 'enabled' && key !== 'cores') {
            issues.push({
                path: `cpu_affinity.${key}`, code: 'unknown-key', severity: 'error',
                message: `cpu_affinity 不支持字段 ${key}`,
            });
        }
    }
    if (Object.prototype.hasOwnProperty.call(value, 'enabled')
        && typeof value.enabled !== 'boolean') {
        issues.push({
            path: 'cpu_affinity.enabled', code: 'type', severity: 'error',
            message: 'cpu_affinity.enabled 必须是布尔值',
        });
    }
    if (Object.prototype.hasOwnProperty.call(value, 'cores')) {
        const cores = value.cores;
        if (!Array.isArray(cores) || cores.length === 0) {
            issues.push({
                path: 'cpu_affinity.cores', code: 'type', severity: 'error',
                message: 'cpu_affinity.cores 必须是非空的逻辑 CPU 编号列表',
            });
            return;
        }
        const seen = new Set();
        cores.forEach((core, index) => {
            if (typeof core !== 'number' || !Number.isInteger(core) || core < 0 || core > 62) {
                issues.push({
                    path: `cpu_affinity.cores[${index}]`, code: 'range', severity: 'error',
                    message: 'cpu_affinity.cores 的编号必须是 0 到 62 的整数',
                });
            }
            else if (seen.has(core)) {
                issues.push({
                    path: `cpu_affinity.cores[${index}]`, code: 'conflict', severity: 'error',
                    message: 'cpu_affinity.cores 不能重复',
                });
            }
            else {
                seen.add(core);
            }
        });
    }
}
/**
 * Validate one candidate document.
 * @param value - parsed JSON the page wants to save.
 * @returns every issue found; an empty list means the shape is acceptable.
 */
export function validateConfig(value) {
    const issues = [];
    if (!isPlainObject(value)) {
        issues.push({ path: '', code: 'type', severity: 'error', message: '配置必须是 JSON 对象' });
        return issues;
    }
    const hasInstances = Object.prototype.hasOwnProperty.call(value, 'instances');
    const hasRoot = Object.prototype.hasOwnProperty.call(value, 'instances_root');
    const shapes = ['target_dir', 'instances', 'instances_root']
        .filter(key => Object.prototype.hasOwnProperty.call(value, key));
    if (shapes.length > 1) {
        issues.push({
            path: shapes[1], code: 'conflict', severity: 'error',
            message: `${shapes.join('、')} 只能选一种：目录池用 instances_root，显式列表用 instances，`
                + '单实例用 target_dir',
        });
    }
    const requiredKeys = hasInstances || hasRoot ? MATCH_REQUIRED_KEYS : REQUIRED_KEYS;
    const allowed = new Set([...REQUIRED_KEYS, ...OPTIONAL_KEYS]);
    for (const key of Object.keys(value)) {
        if (!allowed.has(key)) {
            issues.push({
                path: key, code: 'unknown-key', severity: 'error',
                message: `不支持顶层字段 ${key}（只允许路径字段与 display、spawn、maps_dir、port、seat、instances、instances_root、cpu_affinity）`,
            });
        }
    }
    for (const key of requiredKeys) {
        const field = value[key];
        if (field === undefined) {
            issues.push({ path: key, code: 'required', severity: 'error', message: `${key} 缺失` });
            continue;
        }
        if (typeof field !== 'string') {
            issues.push({ path: key, code: 'type', severity: 'error', message: `${key} 必须是字符串` });
            continue;
        }
        if (field === '') {
            // An empty value means "not configured yet": saving it is fine, but the
            // preparation step will refuse to run until it is filled in.
            issues.push({
                path: key, code: 'empty', severity: 'warning',
                message: `${key} 尚未填写，准备游戏前必须补上`,
            });
            continue;
        }
        if (key !== 'windows_python' && !isAbsolute(field)) {
            issues.push({
                path: key, code: 'not-absolute', severity: 'error',
                message: `${key} 必须是绝对路径`,
            });
        }
    }
    if (Object.prototype.hasOwnProperty.call(value, 'maps_dir')) {
        const field = value.maps_dir;
        if (typeof field !== 'string') {
            issues.push({ path: 'maps_dir', code: 'type', severity: 'error', message: 'maps_dir 必须是字符串' });
        }
        else if (field !== '' && !isAbsolute(field)) {
            issues.push({
                path: 'maps_dir', code: 'not-absolute', severity: 'error',
                message: 'maps_dir 必须是绝对 WSL 路径',
            });
        }
    }
    if (Object.prototype.hasOwnProperty.call(value, 'port')) {
        const field = value.port;
        if (typeof field !== 'number' || !Number.isInteger(field) || field < 1 || field > 65535) {
            issues.push({ path: 'port', code: 'type', severity: 'error', message: 'port 必须是 1 到 65535 的整数' });
        }
    }
    if (Object.prototype.hasOwnProperty.call(value, 'seat')) {
        const field = value.seat;
        if (typeof field !== 'number' || !Number.isInteger(field) || field < 0 || field > 7) {
            issues.push({ path: 'seat', code: 'type', severity: 'error', message: 'seat 必须是 0 到 7 的整数' });
        }
        else if (!hasInstances && !hasRoot) {
            // A pool or explicit list derives the seat from the position.
            const agents = agentCount(value.spawn);
            if (field >= agents) {
                issues.push({
                    path: 'seat', code: 'range', severity: 'error',
                    message: `seat 必须小于 agent 槽位数 ${agents}`,
                });
            }
        }
    }
    if (value.display !== undefined)
        checkDisplay(value.display, issues);
    if (value.spawn !== undefined)
        checkSpawn(value.spawn, issues);
    if (value.cpu_affinity !== undefined)
        checkCpuAffinity(value.cpu_affinity, issues);
    if (hasInstances)
        checkInstances(value.instances, issues, agentCount(value.spawn), value.port);
    if (hasRoot) {
        const root = value.instances_root;
        if (typeof root !== 'string' || root === '') {
            issues.push({
                path: 'instances_root', code: 'required', severity: 'error',
                message: 'instances_root 尚未填写',
            });
        }
        else if (!isAbsolute(root)) {
            issues.push({
                path: 'instances_root', code: 'not-absolute', severity: 'error',
                message: 'instances_root 必须是绝对路径',
            });
        }
        else if (isInteger(value.port)) {
            const last = value.port + agentCount(value.spawn) - 1;
            if (last > 65535) {
                issues.push({
                    path: 'port', code: 'range', severity: 'error',
                    message: `目录池最后一个席位会用到服务端口 ${last}，超出 1–65535`,
                });
            }
        }
    }
    return issues;
}
/**
 * Serialize a validated document the way the file is stored.
 * @param value - the accepted document.
 * @returns UTF-8 text with two-space indentation and a trailing newline.
 */
export function renderConfig(value) {
    return `${JSON.stringify(value, null, 2)}\n`;
}
