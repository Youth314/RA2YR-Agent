// Builds ONLY the browser half; the Node half stays with tsc.
//
// Deliberately no `import ... from 'tsdown'`: this package has no
// node_modules, and tsdown loads its config with a native import resolved from
// this directory. A bare default export is equivalent.
//
// Two load-bearing settings below: `clean` must stay false (lib/ also holds the
// tsc artifacts) and `dts` must stay false (this package declares `types`, so
// tsdown would otherwise try to emit a .d.cts wrapped in the banner/footer).

const id = 'dsh-ra2yr-agent'

// Every specifier the browser shell seeds into the module table
// (packages/client/web/src/platform.ts). Anything else is bundled.
const baseline = [
  'react',
  'react/jsx-runtime',
  'react-dom',
  'react-dom/client',
  '@deepseek-ai/cordis',
  'zod',
  '@tanstack/react-virtual',
  '@deepseek-ai/dsh-client-store',
  '@deepseek-ai/dsh-client-ui-slots',
  '@deepseek-ai/dsh-client-ui-primitives',
  '@deepseek-ai/dsh-client-ui-primitives/client',
  '@deepseek-ai/dsh-client-ui-dockkit',
]

// Extra specifiers a package may expose through dsh.client.external; keep this
// list equal to none unless package.json declares one.
const requested = []

const isRequested = spec => baseline.includes(spec) || requested.includes(spec)
const env = process.env.NODE_ENV ?? 'production'

export default [
  {
    name: `${id}/client`,
    entry: { client: 'src/client/index.tsx' },
    outDir: 'lib',
    format: 'cjs',
    platform: 'browser',
    target: 'es2022',
    dts: false,
    sourcemap: true,
    clean: false,
    deps: {
      neverBundle: [...baseline, ...requested],
      // Reverse tsdown's default (peer deps external): a module we forgot to
      // list fails the build instead of failing at runtime with a missing table.
      alwaysBundle: spec => !isRequested(spec),
    },
    define: {
      'process.env.NODE_ENV': JSON.stringify(env),
    },
    outputOptions: {
      entryFileNames: 'client.js',
      chunkFileNames: 'client.[name].js',
      banner: chunk => `window.__ModuleLoader__.load({ id: ${JSON.stringify(id)}, `
        + `${chunk.isEntry ? '' : `chunk: ${JSON.stringify(chunk.fileName)}, `}factory: (require) => {`,
      footer: 'return module.exports; } });',
      intro: 'var module = { exports: {} }; var exports = module.exports;',
    },
  },
]
