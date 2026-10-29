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
    started;
    opened;
    failure;
    constructor(ctx, config) {
        super(ctx, 'ra2yrConnection');
        const bridge = createBridge(ctx, {
            serverName: config.serverName,
            maxPending: config.maxPending,
            targetSession: config.targetSession,
        });
        this.started = open(ctx, config, bridge.notify, bridge.setOwner).then((connection) => {
            this.opened = connection;
            return connection;
        }, (error) => {
            this.failure = error;
            throw error;
        });
        // A rejection nobody awaited must not crash the profile.
        this.started.catch(() => { });
        ctx.effect(() => () => {
            const connection = this.opened;
            this.opened = undefined;
            if (connection !== undefined)
                void connection.dispose();
        }, 'ra2yr-connection.dispose');
    }
    /**
     * Give up the host role on behalf of a session that was just disposed.
     *
     * Without this a closed host session keeps the role for the life of the MCP
     * process, and every later host session is refused.
     */
    releaseHost(sessionId) {
        const connection = this.opened;
        if (connection === undefined || sessionId === '')
            return;
        void connection.callAs(sessionId, 'release_host', {}).catch(() => {
            // A server without the tool, or a session that was not the host.
        });
    }
    /** Resolve once the child process answered `initialize`. */
    async whenReady() {
        await this.started;
    }
    /** Server instructions, empty until the connection is ready. */
    instructions() {
        return this.opened?.instructions ?? '';
    }
    /** Tools the server listed at connect time. */
    tools() {
        return this.opened?.tools ?? [];
    }
    /** Start-up failure, if any, so the tools row can report it instead of hanging. */
    get startupFailure() {
        return this.failure;
    }
    /** Call one tool on behalf of a session. */
    async call(tool, args, agent, signal) {
        const connection = await this.started;
        return connection.call(tool, args, agent, signal);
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
