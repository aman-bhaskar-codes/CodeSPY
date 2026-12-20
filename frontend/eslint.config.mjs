import js from "@eslint/js";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";

export default tseslint.config(
  {
    ignores: [
      "node_modules/**",
      ".venv/**",
      ".tools/**",
      "dist/**",
      "dist-vscode/**",
      "test-results*/**",
      "coverage/**",
      "playwright-report/**",
      "test-results/**",
      "src/api/generated/**", // Generator-owned SDK; tsc checks its contracts.
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    plugins: { "react-hooks": reactHooks },
    rules: reactHooks.configs.recommended.rules,
  },
  {
    files: ["scripts/**/*.mjs", "tests/**/*.mjs"],
    languageOptions: {
      globals: {
        process: "readonly",
        Buffer: "readonly",
        URL: "readonly",
        console: "readonly",
        window: "readonly",
        document: "readonly",
        localStorage: "readonly",
        sessionStorage: "readonly",
        caches: "readonly",
        crypto: "readonly",
        indexedDB: "readonly",
        TextDecoder: "readonly",
      },
    },
    rules: {
      "no-redeclare": "off",
    },
  },
);
