/**
 * Narrow what a battle Agent can see: its inherited tools and its system prompt.
 *
 * The preset that composes this server decides which tools EXIST and which
 * persona text the Agent carries; this row decides what reaches that Agent's
 * requests. Two registries are narrowed separately because they are separate:
 * `ctx.tools.restrict()` filters the tool layer, while prompt sections are
 * contributed by their own rows and are filtered in the assembly waterfall.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only tool trigger: a rebind announces `agent-preset/selected`,
 * and `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { commonSections, prepareFingerprint, prepareScope, prepareSections } from "./prepare-scope.js";
import { scopeOf, scopeParentOf } from '@deepseek-ai/dsh-scope';
import z from '@deepseek-ai/schemastery';
import { ConfigConflictError, ConfigLocationError, MANIFEST_NAME, defaultRepoRoot, prepareMode, readStatus, resolveConfigPath, saveConfig, targetDirectories } from "./config-surface.js";
import { validateConfig } from "./config-validate.js";
import { registerRoleContext } from "./role.js";
import { MAP_METHODS, mapReply } from "./map-rpc.js";
import { MATCH_CHANNEL, MATCH_METHODS, configView, MatchJobRunner, matchResponse } from "./match-surface.js";
import { PrepareRunner } from "./prepare-runner.js";
import { prepareStageOrder } from "./prepare-progress.js";
import { SurfacePolicy } from "./policy.js";
import { LearningSandboxPolicy } from "./learning-policy.js";
import { learningWorkspace, roleToolDenial } from "./learning.js";
import { DEFAULT_HOST_KEPT_SECTIONS, DEFAULT_KEPT_SECTIONS, selectSections } from "./sections.js";
/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-agent';
/** Services the narrowing is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents', 'workingDirectory', 'sandboxPolicy',
    'sessions', 'sessionPersistence', 'sessionProjections', 'sessionQuery'];
/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
    presetId: z.string().default('ra2yr'),
    hostPresetId: z.string().default('ra2yr-host'),
    toolPrefix: z.string().default('mcp__ra2yr__'),
    keepSections: z.array(String).default([...DEFAULT_KEPT_SECTIONS]),
    hostKeepSections: z.array(String).default([...DEFAULT_HOST_KEPT_SECTIONS]),
    repoRoot: z.string().default(''),
    dropSources: z.array(String).default(['plugin:dsh-codegraph']),
    denyInHost: z.array(String).default(['spawn_teammate']),
});
/** Absolute path of the client RPC channel this bundle owns. */
const CONFIG_CHANNEL = '/api/ra2yr-config';
/** Endpoint the settings page calls for one read-only snapshot. */
const STATUS_METHOD = 'ra2yr-config/status';
/** Endpoint the settings page calls to replace the file. */
const SAVE_METHOD = 'ra2yr-config/save';
/** Endpoint that starts one preparation job. */
const PREPARE_METHOD = 'ra2yr-config/prepare';
/** Endpoint the page polls for the preparation job. */
const PREPARE_STATUS_METHOD = 'ra2yr-config/prepare-status';
/** Hard cap for one preparation run; hashing large artifacts is slow. */
const PREPARE_TIMEOUT_MS = 600_000;
/**
 * Keep a preset's Agents on this server's tools and sections, and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity, surviving tool prefix and section names.
 */
export function apply(ctx, config) {
    const composed = (agent) => ctx.get('agentPresets')?.composedPreset(agent.ctx);
    const policy = new SurfacePolicy({
        composedPreset: composed,
        inheritedToolNames: agent => {
            const scope = scopeOf(agent.ctx);
            if (scope === undefined)
                throw new Error('RA2YR 工具限制需要 Agent 工具作用域。');
            return ctx.tools.schemas(scopeParentOf(scope)).map(tool => tool.name);
        },
        liveAgents: () => ctx.agents.list(),
    }, {
        playerPresetId: config.presetId,
        hostPresetId: config.hostPresetId,
        toolPrefix: config.toolPrefix,
    });
    const learningPolicy = ctx.sandboxPolicy instanceof LearningSandboxPolicy ? ctx.sandboxPolicy : undefined;
    learningPolicy?.setRoleIds(config.presetId, config.hostPresetId);
    const roleOf = (agent) => {
        const preset = composed(agent);
        if (preset === config.hostPresetId)
            return 'host';
        return preset === config.presetId ? 'player' : undefined;
    };
    const isRoom = (agent) => roleOf(agent) !== undefined;
    const reconcileMask = (agent) => { policy.reconcile(agent); };
    const reconcileMasks = () => { for (const agent of ctx.agents.list())
        reconcileMask(agent); };
    ctx.tools.guard(exec => {
        const agent = exec.agent;
        if (agent === undefined)
            return undefined;
        const role = roleOf(agent);
        if (role === undefined)
            return undefined;
        if (exec.name === 'spawn_player' && role !== 'host')
            return '仅主持可派生玩家。';
        const denial = roleToolDenial(exec.name, exec.arguments, role, config.toolPrefix);
        if (denial !== undefined)
            return denial;
        if (role === 'host'
            && ['read', 'read_image', 'glob', 'grep', 'write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch'].includes(exec.name)) {
            const workspace = learningWorkspace();
            if (workspace.error !== undefined)
                return workspace.error;
            if (learningPolicy === undefined)
                return '学习沙箱 policy 未挂载；不能仅凭 cwd 宣称写入隔离。';
            if (['write', 'edit'].includes(exec.name)
                && ctx.get('fs')?.sandboxMode === undefined) {
                return '文件 sandbox enforcement 不可用；拒绝学习写入。';
            }
            if (exec.name === 'bash'
                && ctx.get('shell')?.sandboxMode === undefined) {
                return 'bash sandbox enforcement 不可用；拒绝执行命令。';
            }
        }
        return undefined;
    });
    // Fallback: the assembly hook above normally commits the directory before
    // this runs, and this keeps a step that skipped assembly consistent.
    ctx.on('agent/pre-step', async (payload, next) => {
        const agent = payload.agent;
        reconcileMask(agent);
        if (isRoom(agent)) {
            const workspace = learningWorkspace();
            if (workspace.root !== undefined && ctx.workingDirectory.get(agent.session) !== workspace.root) {
                await ctx.workingDirectory.set(agent, workspace.root);
            }
        }
        return next();
    }, { prepend: true });
    // Agent-scoped tools (the Team plugin registers them per Agent) are out of
    // reach of the mask, so the host's forbidden calls are refused at dispatch:
    // a teammate would inherit the host preset instead of composing the battle one.
    const denyInHost = new Set(config.denyInHost.filter(name => name !== ''));
    ctx.on('tools/pre-execute', async (exec, next) => {
        const agent = exec.agent;
        if (agent !== undefined && denyInHost.has(exec.name)
            && composed(agent) === config.hostPresetId) {
            return { kind: 'deny', reason: `主持会话不使用 ${exec.name}；派生玩家请用 spawn_player。` };
        }
        return next();
    });
    const sourceKind = (message) => message?.source?.kind;
    const dropped = new Set([
        ...config.dropSources.filter(kind => kind !== ''),
        // Only relevant mid-turn: the step-1 case above ends the turn instead.
        'subagent-settled',
    ]);
    // Two kinds of message are noise inside a game room: another plugin's
    // automatic context (CodeGraph front-loads a structural excerpt into every
    // user prompt) and a player's per-turn settlement notice. Both are removed
    // the moment they enter the inbox, so they never claim a turn, never wake an
    // idle host and never interrupt a running one. Filtering at the step instead
    // would have to reject the step (`blocked` ends the turn) or enter it empty.
    const roomOf = (preset) => preset !== undefined && (preset === config.presetId || preset === config.hostPresetId);
    ctx.on('agent/inbox/inserted', ({ agent, message }) => {
        if (!roomOf(composed(agent)))
            return;
        const kind = sourceKind(message);
        if (kind === undefined || !dropped.has(kind))
            return;
        if (agent.inbox.remove(message.id)) {
            ctx.logger.info(`dsh-ra2yr-agent: dropped an injected ${kind} message before it entered a turn`);
        }
    });
    // Backstop for a message that a driver already claimed before the removal ran.
    ctx.on('agent/pre-step', async (payload, next) => {
        if (!roomOf(composed(payload.agent)))
            return next();
        const decision = await next();
        if (decision.kind !== 'enter' || dropped.size === 0)
            return decision;
        const kept = decision.messages.filter(message => {
            const kind = sourceKind(message);
            return kind === undefined || !dropped.has(kind);
        });
        if (kept.length === decision.messages.length)
            return decision;
        ctx.logger.info(`dsh-ra2yr-agent: dropped ${String(decision.messages.length - kept.length)} injected message(s)`);
        // Never reject: a rejected step discards claimed work and ends the turn.
        return { ...decision, messages: kept };
    });
    ctx.on('agent/created', ({ agent }) => {
        reconcileMask(agent);
        return undefined;
    });
    ctx.on('agent-preset/selected', () => {
        reconcileMasks();
        return undefined;
    });
    ctx.on('tools/change', () => {
        reconcileMasks();
        return undefined;
    });
    ctx.on('agent/disposed', ({ agent }) => {
        policy.forget(agent);
        return undefined;
    });
    ctx.effect(() => () => { policy.dispose(); }, 'ra2yr-agent.masks');
    // Sections are registered by the plugins that own them, so a battle turn
    // narrows them here; the tool mask above cannot reach this registry.
    ctx.on('system-prompt/assemble', async (_assembly, context, next) => {
        const agent = context.agent;
        if (agent === undefined)
            return next();
        const preset = composed(agent);
        if (preset !== config.presetId && preset !== config.hostPresetId)
            return next();
        // The prompt is assembled before `agent/pre-step`, so a switch there would
        // leave this assembly — and any cwd-dependent baseline — on the old
        // directory. Commit the room's directory before the other hooks run.
        const workspace = learningWorkspace();
        if (workspace.root !== undefined
            && ctx.workingDirectory.get(agent.session) !== workspace.root) {
            try {
                await ctx.workingDirectory.set(agent, workspace.root, context.signal);
            }
            catch (error) {
                ctx.logger.warn(`dsh-ra2yr-agent: could not switch the room to the learning workspace: ${String(error)}`);
            }
        }
        const upstream = await next();
        // The host keeps its maintenance tool guidance; both roles still exclude the
        // profile's unrelated plugin sections.
        const kept = preset === config.hostPresetId ? config.hostKeepSections : config.keepSections;
        return { ...upstream, sections: selectSections(upstream.sections, kept) };
    }, { prepend: true });
    // The settings page reads through DSH's authenticated /api bridge: a route
    // here inherits the browser session auth the carrier already enforces, so the
    // page needs no separate credential and no Remote code generation.
    const matchJobs = new MatchJobRunner();
    ctx.inject(['connection'], (scoped) => {
        for (const method of [STATUS_METHOD, SAVE_METHOD, PREPARE_METHOD, PREPARE_STATUS_METHOD,
            ...MAP_METHODS]) {
            scoped.effect(() => scoped.connection.fetch.register({
                path: `${CONFIG_CHANNEL}/${method.slice('ra2yr-config/'.length)}`,
                methods: ['POST'],
                requestBody: 'buffered',
                fetch: (request) => configResponse(request, config.repoRoot, method),
            }), `ra2yr-agent: config ${method} route`);
        }
        // The match panel drives the lifecycle on the profile's single MCP
        // connection; the service is resolved per request so a slowly starting
        // connection does not keep the routes from being registered.
        for (const method of MATCH_METHODS) {
            scoped.effect(() => scoped.connection.fetch.register({
                path: `${MATCH_CHANNEL}/${method.slice('ra2yr-match/'.length)}`,
                methods: ['POST'],
                requestBody: 'buffered',
                fetch: (request) => matchResponse(request, method, {
                    connection: () => scoped.get('ra2yrConnection'),
                    jobs: matchJobs,
                    config: () => matchConfigSnapshot(config.repoRoot),
                }),
            }), `ra2yr-agent: match ${method} route`);
        }
    });
    registerRoleContext(ctx, roleOf, agent => ctx.workingDirectory.get(agent.session));
    ctx.effect(() => () => { runner.dispose(); }, 'ra2yr-agent: prepare runner');
    ctx.effect(() => () => { matchJobs.dispose(); }, 'ra2yr-agent: match runner');
}
/** One RPC reply in the Connection envelope; failures stay JSON too. */
function reply(rpcId, result) {
    return Response.json({ type: 'server-response', rpcId, result });
}
/**
 * Answer one configuration request.
 * @param request - the authenticated POST the carrier already admitted.
 * @param repoRoot - configured checkout root, or empty for this module's own.
 * @param method - endpoint this route owns.
 * @returns the envelope response, or a bare 4xx for a malformed call.
 */
async function configResponse(request, repoRoot, method) {
    return withEnvelope(request, method, (payload) => {
        const repository = repoRoot === '' ? defaultRepoRoot() : repoRoot;
        const resolved = resolveConfigPath(repository);
        if (method === STATUS_METHOD) {
            return { ok: true, value: readStatus(resolved.path, resolved.origin) };
        }
        if (MAP_METHODS.includes(method)) {
            return mapReply(method, payload, readStatus(resolved.path, resolved.origin).content);
        }
        if (method === PREPARE_STATUS_METHOD) {
            return { ok: true, value: runner.snapshot() };
        }
        if (method === PREPARE_METHOD) {
            return prepareReply(resolved.path, repoRoot === '' ? defaultRepoRoot() : repoRoot);
        }
        return saveReply(resolved.path, payload, repository);
    });
}
/**
 * Read the match panel's configuration summary.
 *
 * Kept in the host entry rather than the shared match surface: the browser
 * imports that module for its view types only, and must not pull node:fs into
 * its type-checking program.
 * @param repoRoot - configured checkout root, or empty for this module's own.
 * @returns path, existence and parsed content; never throws for a missing file.
 */
function matchConfigSnapshot(repoRoot) {
    let resolved;
    try {
        resolved = resolveConfigPath(repoRoot === '' ? defaultRepoRoot() : repoRoot, process.env);
    }
    catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        return {
            view: configView('', false, null, message),
            content: null,
            error: message,
        };
    }
    const status = readStatus(resolved.path, resolved.origin);
    return {
        view: configView(resolved.path, status.exists, status.content, status.parseError),
        content: status.content,
        error: status.content === null ? status.parseError : null,
    };
}
/**
 * Validate the Connection envelope and turn a handler result into a response.
 * @param request - the authenticated POST the carrier already admitted.
 * @param method - endpoint this route owns; a mismatched method is rejected.
 * @param handle - builds the RPC result for one payload.
 * @returns the envelope response, or a bare 4xx for a malformed call.
 */
async function withEnvelope(request, method, handle) {
    if (request.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase() !== 'application/json') {
        return new Response('content type must be application/json', { status: 415 });
    }
    let body;
    try {
        body = await request.json();
    }
    catch {
        return new Response('invalid JSON', { status: 400 });
    }
    const envelope = body;
    if (envelope?.type !== 'client-request' || envelope.method !== method
        || typeof envelope.rpcId !== 'string') {
        return new Response('invalid RPC envelope', { status: 400 });
    }
    try {
        return reply(envelope.rpcId, await handle(envelope.payload));
    }
    catch (error) {
        if (error instanceof ConfigLocationError) {
            return reply(envelope.rpcId, {
                ok: false,
                error: { code: 'game-runtime/config-location', message: error.message, details: {} },
            });
        }
        if (error instanceof ConfigConflictError) {
            return reply(envelope.rpcId, {
                ok: false,
                error: {
                    code: 'game-runtime/conflict',
                    message: error.message,
                    details: { expected: error.expected, actual: error.actual },
                },
            });
        }
        return reply(envelope.rpcId, {
            ok: false,
            error: { code: 'internal', message: error instanceof Error ? error.message : String(error), details: {} },
        });
    }
}
/** Reject one save attempt with the issues that blocked it. */
function invalid(issues) {
    return {
        ok: false,
        error: {
            code: 'game-runtime/invalid',
            message: '配置未通过校验',
            details: { issues: issues.filter(issue => issue.severity === 'error') },
        },
    };
}
/**
 * Validate and persist one draft.
 * @param configPath - absolute config path.
 * @param payload - `{ content, baseRevision }` from the page.
 * @returns the RPC result: saved value, invalid issues, or an internal failure.
 */
function saveReply(configPath, payload, repoRoot) {
    const draft = payload;
    if (typeof draft !== 'object' || draft === null) {
        return { ok: false, error: { code: 'gateway/bad-request', message: '缺少请求内容', details: {} } };
    }
    const { content, baseRevision } = draft;
    if (typeof content !== 'object' || content === null || Array.isArray(content)) {
        return { ok: false, error: { code: 'gateway/bad-request', message: 'content 必须是对象', details: {} } };
    }
    if (baseRevision !== null && typeof baseRevision !== 'string') {
        return { ok: false, error: { code: 'gateway/bad-request', message: 'baseRevision 必须是字符串或 null', details: {} } };
    }
    const issues = validateConfig(content);
    if (issues.some(issue => issue.severity === 'error'))
        return invalid(issues);
    const saved = saveConfig(configPath, baseRevision, content, repoRoot);
    return {
        ok: true,
        value: {
            revision: saved.revision,
            previousRevision: saved.previousRevision,
            prepare: prepareMode(content),
            issues,
        },
    };
}
/** One preparation job per host, shared by every page that asks. */
const runner = new PrepareRunner();
/**
 * Start a preparation run against the file on disk.
 * @param configPath - absolute config path.
 * @param repoRoot - checkout root holding `scripts/prepare_game.py`.
 * @returns the job snapshot, or a refusal when the config cannot be prepared.
 */
/**
 * Whether a scoped update can rewrite the generated files of every seat.
 * @param content - the configuration being prepared.
 * @returns false when a record predates one of those files, forcing a full pass.
 */
function scopedUpdateCovers(content) {
    const directories = targetDirectories(content);
    if (directories.length === 0)
        return false;
    for (const directory of directories) {
        try {
            const record = JSON.parse(readFileSync(join(directory, MANIFEST_NAME), 'utf8'));
            const files = record?.files;
            if (!Array.isArray(files))
                return false;
            const names = files.map(entry => entry?.file);
            for (const required of ['spawn.ini', 'ra2yrcpp.json', 'instance.json']) {
                if (!names.includes(required))
                    return false;
            }
        }
        catch {
            return false;
        }
    }
    return true;
}
/**
 * Start a preparation run against the file on disk.
 * @param configPath - absolute config path.
 * @param repoRoot - checkout root holding `scripts/prepare_game.py`.
 * @returns the job snapshot, or a refusal when the config cannot be prepared.
 */
function prepareReply(configPath, repoRoot) {
    const status = readStatus(configPath, 'default');
    if (status.content === null) {
        return {
            ok: false,
            error: { code: 'game-runtime/not-ready', message: '配置不可读取，无法准备', details: {} },
        };
    }
    const { mode, reason } = prepareMode(status.content);
    if (mode === 'blocked' || reason !== null) {
        return {
            ok: false,
            error: {
                code: 'game-runtime/not-ready',
                message: reason ?? '当前状态无法准备',
                details: { mode },
            },
        };
    }
    const script = join(repoRoot, 'scripts', 'prepare_game.py');
    const sections = prepareSections(script, status.content);
    const fingerprint = prepareFingerprint(sections);
    // Each prepared directory records what its run consumed, so a seat prepared
    // from another configuration is never mistaken for a current one.
    const states = status.instances.map(instance => instance.manifest?.prepare ?? null);
    const prepared = states.length > 0
        && states.every(state => state !== null && state.fingerprint === fingerprint);
    // Re-running prepare rewrites a multi-gigabyte directory for nothing when the
    // deployed files still match the record and every seat consumed these inputs.
    if (mode === 'update' && prepared && status.ready.startReady) {
        return { ok: true, value: { accepted: false, skipped: true, mode, fingerprint } };
    }
    // Only the spawn block moved: rewriting spawn.ini alone skips the verification
    // and the copy pass over the whole prepared directory.
    const scope = mode === 'update' ? prepareScope(commonSections(states), sections) : 'full';
    // A spawn-only change must rewrite every generated runtime file, or the
    // record, the spawn configuration and the service port drift apart. It can
    // only be scoped when each record already lists those files.
    const only = scope === 'spawn' && scopedUpdateCovers(status.content)
        ? ['--only', 'spawn.ini,ra2yrcpp.json,instance.json']
        : [];
    const python = process.env.RA2YR_PYTHON ?? 'python3';
    const plan = {
        command: [python, script, '--config', configPath,
            ...(mode === 'update' ? ['--update', ...only] : []),
            '--prepare-state', JSON.stringify({ fingerprint, sections })],
        cwd: repoRoot,
        timeoutMs: PREPARE_TIMEOUT_MS,
        stages: prepareStageOrder(mode, scope),
    };
    const accepted = runner.start(plan);
    return { ok: true, value: { accepted, skipped: false, mode, scope, only, fingerprint,
            job: runner.snapshot() } };
}
