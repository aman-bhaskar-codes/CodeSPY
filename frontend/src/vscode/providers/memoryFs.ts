import {
  FileSystemProviderCapabilities,
  InMemoryFileSystemProvider,
  registerCustomProvider,
} from "@codingame/monaco-vscode-files-service-override";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import { FIXTURE_FILES } from "../fixture";

export const SNAPSHOT_SCHEME = "codespy-snapshot";
export const WORKSPACE_SCHEME = "codespy-workspace";
export const WORKSPACE_FILE = "/.codespy/codespy.code-workspace";

/** A snapshot is immutable: the provider says so, and VS Code shows its read-only wording. */
class ReadOnlyFs extends InMemoryFileSystemProvider {
  override get capabilities(): FileSystemProviderCapabilities {
    return (
      FileSystemProviderCapabilities.FileReadWrite |
      FileSystemProviderCapabilities.PathCaseSensitive |
      FileSystemProviderCapabilities.Readonly
    );
  }
}

async function seed(
  provider: InMemoryFileSystemProvider,
  scheme: string,
  files: Record<string, string>,
) {
  const encoder = new TextEncoder();
  const made = new Set<string>();
  for (const [path, text] of Object.entries(files)) {
    const parts = path.split("/");
    for (let i = 1; i < parts.length; i++) {
      const dir = "/" + parts.slice(0, i).join("/");
      if (!made.has(dir)) {
        made.add(dir);
        await provider.mkdir(URI.from({ scheme, path: dir }));
      }
    }
    await provider.writeFile(URI.from({ scheme, path: "/" + path }), encoder.encode(text), {
      create: true,
      overwrite: true,
      unlock: false,
      atomic: false,
    });
  }
}

/** Registers both file systems with fixture content. VSC-2 replaces the memory with the backend routes. */
export async function registerFixtureFileSystems(): Promise<void> {
  const readonly = new ReadOnlyFs();
  await seed(readonly, SNAPSHOT_SCHEME, FIXTURE_FILES);
  registerCustomProvider(SNAPSHOT_SCHEME, readonly);
  const workspace = new InMemoryFileSystemProvider();
  await seed(workspace, WORKSPACE_SCHEME, FIXTURE_FILES);
  await workspace.mkdir(URI.from({ scheme: WORKSPACE_SCHEME, path: "/.codespy" }));
  // The window opens a multi-root workspace: the session's workspace and the read-only snapshot.
  await workspace.writeFile(
    URI.from({ scheme: WORKSPACE_SCHEME, path: WORKSPACE_FILE }),
    new TextEncoder().encode(
      JSON.stringify({
        folders: [
          { name: "Workspace", uri: `${WORKSPACE_SCHEME}:/` },
          { name: "Snapshot (read-only)", uri: `${SNAPSHOT_SCHEME}:/` },
        ],
      }),
    ),
    { create: true, overwrite: true, unlock: false, atomic: false },
  );
  registerCustomProvider(WORKSPACE_SCHEME, workspace);
}
