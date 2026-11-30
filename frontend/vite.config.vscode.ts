import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { fileURLToPath } from "node:url";

/**
 * The VSC-0 spike build: the VS Code workbench (Code - OSS through monaco-vscode-api) in its own entry,
 * `vscode.html`. It shares nothing with the default build, so the React shell is untouched.
 */
const inlineVscodeCss: Plugin = {
  name: "load-vscode-css-as-string",
  enforce: "pre",
  async resolveId(source, importer, options) {
    const resolved = await this.resolve(source, importer, options);
    if (resolved == null) return undefined;
    if (
      /node_modules\/(@codingame\/monaco-vscode|vscode|monaco-editor).*\.css$/.test(
        resolved.id,
      )
    )
      return { ...resolved, id: resolved.id + "?inline" };
    return undefined;
  },
};

/** The old shell's standalone Monaco setup is replaced by the workbench's own editor (see the stub). */
const stubMonacoSetup: Plugin = {
  name: "stub-old-monaco-setup",
  enforce: "pre",
  async resolveId(source, importer, options) {
    if (!/(^|\/)monacoSetup$/.test(source)) return undefined;
    const resolved = await this.resolve(source, importer, { ...options, skipSelf: true });
    if (resolved && /src\/features\/editor\/monacoSetup\.ts$/.test(resolved.id))
      return fileURLToPath(new URL("./src/vscode/stubs/monacoSetup.ts", import.meta.url));
    return undefined;
  },
};

export default defineConfig({
  plugins: [inlineVscodeCss, stubMonacoSetup, react()],
  build: {
    target: "esnext",
    // Small assets stay files: the workbench fetches its extension manifests and grammars, and a data: URL
    // would need `data:` in connect-src.
    assetsInlineLimit: 0,
    outDir: "dist-vscode",
    rollupOptions: {
      input: fileURLToPath(new URL("./vscode.html", import.meta.url)),
    },
  },
  worker: { format: "es" },
  resolve: {
    // One Monaco for the whole page: the workbench's own editor API.
    alias: [
      // One Monaco for the whole page: the workbench's own editor API.
      { find: /^monaco-editor$/, replacement: "@codingame/monaco-vscode-editor-api" },
      {
        find: /^monaco-editor\/esm\/(.*)$/,
        replacement: "@codingame/monaco-vscode-editor-api/esm/$1",
      },
    ],
    dedupe: ["vscode"],
  },
  optimizeDeps: {
    include: [
      "@codingame/monaco-vscode-api/extensions",
      "@codingame/monaco-vscode-api",
      "@codingame/monaco-vscode-api/monaco",
      "vscode/localExtensionHost",
      "@vscode/vscode-languagedetection",
      "marked",
    ],
  },
  server: {
    host: "127.0.0.1",
    port: 5200,
    strictPort: true,
    // Against a local API (scripts/agent_local.py, which allows the origin http://127.0.0.1:5173: start this server
    // with --port 5173). The tests use the fixture and never call it.
    proxy: { "/api": { target: "http://127.0.0.1:8000", ws: true } },
  },
  preview: { host: "127.0.0.1", port: 5201, strictPort: true },
});
