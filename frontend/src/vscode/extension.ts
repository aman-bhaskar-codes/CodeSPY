import { ExtensionHostKind } from "@codingame/monaco-vscode-extensions-service-override";
import { registerExtension } from "@codingame/monaco-vscode-api/extensions";
import fileIconThemeUrl from "./theme/file-icon-theme.json?url";
import darkTheme from "./theme/codespy-dark.json?url";
import lightTheme from "./theme/codespy-light.json?url";
import highContrastTheme from "./theme/codespy-hc.json?url";
import iconTheme from "./theme/product-icon-theme.json?url";
import iconFont from "./theme/codespy-icons.woff?url";

const fileIconSvgs = import.meta.glob<string>("./theme/icons/files/*.svg", {
  eager: true,
  query: "?url",
  import: "default",
});

/**
 * Registers `codespy.core`, the one built-in main-thread extension: the colour theme and the product icon
 * theme here; providers, views and commands move in during the later phases.
 */
export function registerCore() {
  const extension = registerExtension(
    {
      name: "core",
      publisher: "codespy",
      version: "0.0.1",
      engines: { vscode: "*" },
      contributes: {
        commands: [
          {
            command: "codespy.newProject",
            title: "New Project...",
            category: "CodeSPY",
          },
          {
            command: "codespy.openCodebase",
            title: "Open Codebase...",
            category: "CodeSPY",
          },
          {
            command: "codespy.openLocalFolder",
            title: "Open Local Folder...",
            category: "CodeSPY",
          },
          {
            command: "codespy.cloneRepository",
            title: "Import from GitHub...",
            category: "CodeSPY",
          },
        ],
        menus: {
          "menubar/file": [
            { command: "codespy.newProject", group: "1_open@0" },
            { command: "codespy.openCodebase", group: "1_open@1" },
          ],
        },
        themes: [
          {
            id: "CodeSPY Dark",
            label: "CodeSPY Dark",
            uiTheme: "vs-dark",
            path: "./themes/codespy-dark.json",
          },
          {
            id: "CodeSPY Light",
            label: "CodeSPY Light",
            uiTheme: "vs",
            path: "./themes/codespy-light.json",
          },
          {
            id: "CodeSPY High Contrast",
            label: "CodeSPY High Contrast",
            uiTheme: "hc-black",
            path: "./themes/codespy-hc.json",
          },
        ],
        iconThemes: [
          {
            id: "codespy-files",
            label: "CodeSPY Files",
            path: "./file-icon-theme.json",
          },
        ],
        productIconThemes: [
          {
            id: "codespy-icons",
            label: "CodeSPY Icons",
            path: "./icons/product-icon-theme.json",
          },
        ],
      },
    },
    ExtensionHostKind.LocalProcess,
  );
  extension.registerFileUrl(
    "/themes/codespy-dark.json",
    new URL(darkTheme, import.meta.url).toString(),
  );
  extension.registerFileUrl(
    "/themes/codespy-light.json",
    new URL(lightTheme, import.meta.url).toString(),
  );
  extension.registerFileUrl(
    "/themes/codespy-hc.json",
    new URL(highContrastTheme, import.meta.url).toString(),
  );
  extension.registerFileUrl(
    "/file-icon-theme.json",
    new URL(fileIconThemeUrl, import.meta.url).toString(),
  );
  for (const [path, url] of Object.entries(fileIconSvgs))
    extension.registerFileUrl(
      `/icons/files/${path.split("/").pop()}`,
      new URL(url, import.meta.url).toString(),
    );
  extension.registerFileUrl(
    "/icons/product-icon-theme.json",
    new URL(iconTheme, import.meta.url).toString(),
  );
  extension.registerFileUrl(
    "/icons/codespy-icons.woff",
    new URL(iconFont, import.meta.url).toString(),
  );
  return extension;
}
