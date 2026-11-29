import { ExtensionHostKind } from "@codingame/monaco-vscode-extensions-service-override";
import { registerExtension } from "@codingame/monaco-vscode-api/extensions";

/** Activates `codespy.core`, the one built-in main-thread extension. */
export async function activateCore(): Promise<void> {
  const { getApi } = registerExtension(
    {
      name: "core",
      publisher: "codespy",
      version: "0.0.1",
      engines: { vscode: "*" },
    },
    ExtensionHostKind.LocalProcess,
  );
  await getApi();
}
