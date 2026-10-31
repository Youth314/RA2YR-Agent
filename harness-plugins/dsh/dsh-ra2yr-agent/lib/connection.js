/**
 * Profile-root half of the bundle: one MCP child process for the whole profile.
 *
 * Mounted in the host plane, so exactly one connection exists no matter how
 * many presets publish its tools. Preset rows inject the published service and
 * register only the tools their preset is allowed to see.
 *
 * @module dsh-ra2yr-agent/connection
 */
import { Service } from '@deepseek-ai/cordis';
import { Config as ConfigSchema } from "./config.js";
import { open } from "./connector.js";
import { createBridge } from "./bridge.js";
/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-connection';
/** The bridge delivers through these services, so wait for them. */
export const inject = ['agents', 'sessions'];
/**
 * The connection every preset shares.
 *
 * Construction starts the child process; callers wait with {@link whenReady}
 * before publishing anything derived from the server's tool list.
 */
export class Ra2yrConnection extends Service {
    static inject = ['agents', 'sessions'];
    // Plain properties, never `#private`: Cordis serves a Service through views
    // created from its prototype, and a private brand check fails on a view —
    // every call would throw "Receiver must be an instance of class ...".
    // Mutable life lives in one shared object so a view and the instance agree.
    state = { started: Promise.resolve(), opened: undefined, connecting: undefined, failure: undefined };
    hostContext;
    settings;
    bridge;
    constructor(ctx, config) {
        super(ctx, 'ra2yrConnection');
        const bridge = createBridge(ctx, {
            serverName: config.serverName,
            maxPending: config.maxPending,
            targetSession: config.targetSession,
        });
        this.settings = config;
        this.hostContext = ctx;
        this.bridge = bridge;
        this.state.started = this.waitReady();
        this.state.started.catch(() => { });
        ctx.effect(() => () => {
            const connection = this.state.opened;
            this.state.opened = undefined;
            if (connection !== undefined)
                void connection.dispose();
        }, 'ra2yr-connection.dispose');
    }
    /**
     * Open one child process, or reuse the live one.
     *
     * A stdio server that dies takes its tools with it until the profile is
     * reloaded; reopening on the next call keeps a crash from ending the session.
     */
    connect() {
        const state = this.state;
        if (state.opened !== undefined)
            return Promise.resolve(state.opened);
        if (state.connecting !== undefined)
            return state.connecting;
        state.connecting = open(this.hostContext, this.settings, this.bridge.notify, this.bridge.setOwner, () => { state.opened = undefined; })
            .then((connection) => {
            state.opened = connection;
            state.connecting = undefined;
            return connection;
        }, (error) => {
            state.connecting = undefined;
            state.failure = error;
            throw error;
        });
        return state.connecting;
    }
    /**
     * Connect, retrying until the child answers.
     *
     * A failed launch used to leave the profile without tools for the rest of
     * its life: nothing published them, so nothing ever asked the connection
     * again. Retrying turns a slow or transient start into a delay instead of a
     * dead end, and the delay is what the operator sees in the log.
     */
    async waitReady() {
        let attempt = 0;
        for (;;) {
            try {
                await this.connect();
                return;
            }
            catch {
                attempt += 1;
                this.hostContext.logger.error(`dsh-ra2yr-agent: cannot start the ${this.settings.serverName} MCP server `
                    + `(attempt ${String(attempt)}; inspect explicit diagnostics)`);
                const delay = Math.min(1000 * 2 ** Math.min(attempt - 1, 4), 15_000);
                await new Promise(resolve => setTimeout(resolve, delay));
            }
        }
    }
    /** Run one call, reopening once when the transport under it has died. */
    async use(action) {
        const connection = await this.connect();
        try {
            return await action(connection);
        }
        catch (error) {
            this.state.opened = undefined;
            this.state.connecting = undefined;
            void connection.dispose().catch(() => { });
            const retried = await this.connect();
            return action(retried);
        }
    }
    /**
     * Give up the host role on behalf of a session that was just disposed.
     *
     * Without this a closed host session keeps the role for the life of the MCP
     * process, and every later host session is refused.
     */
    releaseHost(sessionId) {
        const connection = this.state.opened;
        if (connection === undefined || sessionId === '')
            return;
        void this.use(current => current.callAs(sessionId, 'release_host', {})).catch(() => {
            // A server without the tool, or a session that was not the host.
        });
    }
    /** Resolve once the child process answered `initialize`. */
    async whenReady() {
        await this.state.started;
    }
    /** Server instructions, empty until the connection is ready. */
    instructions() {
        return this.state.opened?.instructions ?? '';
    }
    /** Tools the server listed at connect time. */
    tools() {
        return this.state.opened?.tools ?? [];
    }
    /** Start-up failure, if any, so the tools row can report it instead of hanging. */
    get startupFailure() {
        return this.state.failure;
    }
    /** Call one tool on behalf of a session. */
    async call(tool, args, agent, signal) {
        return this.use(connection => connection.call(tool, args, agent, signal));
    }
}
/**
 * Publish the connection for the profile.
 * @param ctx - profile-root context.
 * @param config - transport, server name and delivery policy.
 */
export async function apply(ctx, config) {
    const connection = new Ra2yrConnection(ctx, config);
    // Mounting must not block the profile on a game server that is slow to
    // answer; the publisher rows wait for readiness instead.
    if (config.failOnStartupError)
        await connection.whenReady();
}
export { ConfigSchema as Config };
