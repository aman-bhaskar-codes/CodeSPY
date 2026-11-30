import { getService } from "@codingame/monaco-vscode-api";
import { IFileService } from "@codingame/monaco-vscode-api/vscode/vs/platform/files/common/files.service";
import { defaultUserConfigurationFile } from "@codingame/monaco-vscode-configuration-service-override/common";
import { defaultUserKeybindindsFile } from "@codingame/monaco-vscode-keybindings-service-override";
import { realPreferencesApi } from "./api";
import { initialContent, loadInitial, startSync, type Kind } from "./sync";

type Loaded = Awaited<ReturnType<typeof loadInitial>>;

/** Starts saving the two user files to the server whenever the workbench changes them. Call after the workbench starts. */
export async function startPreferenceSync(loaded: Loaded): Promise<void> {
  const files = await getService(IFileService);
  const api = realPreferencesApi();
  const targets: [Kind, typeof defaultUserConfigurationFile][] = [
    ["settings", defaultUserConfigurationFile],
    ["keybindings", defaultUserKeybindindsFile],
  ];
  for (const [kind, uri] of targets) {
    const sync = startSync({
      api,
      kind,
      revision: loaded.offline ? -1 : loaded[kind].revision,
      initial: initialContent(kind, loaded[kind]),
      watch: (onChange) => {
        const listener = files.onDidFilesChange((event) => {
          if (event.contains(uri)) onChange();
        });
        return () => listener.dispose();
      },
      read: async () => (await files.readFile(uri)).value.toString(),
      onError: () => {
        /* a failed save is retried with the next change; the file in the browser is still the person's own */
      },
    });
    // Nothing stored yet: whatever this browser already holds becomes the person's saved copy.
    if (!loaded.offline && loaded[kind].revision === 0) void sync.flush();
  }
}
