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

export default defineConfig({
  plugins: [inlineVscodeCss, react()],
  build: {
    target: "esnext",
    outDir: "dist-vscode",
    rollupOptions: {
      input: fileURLToPath(new URL("./vscode.html", import.meta.url)),
    },
  },
  worker: { format: "es" },
  resolve: {
    // One Monaco for the whole page: the workbench's own editor API.
    alias: { "monaco-editor": "@codingame/monaco-vscode-editor-api" },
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
  server: { host: "127.0.0.1", port: 5200, strictPort: true },
  preview: { host: "127.0.0.1", port: 5201, strictPort: true },
});
