import {
  InMemoryFileSystemProvider,
  registerCustomProvider,
} from "@codingame/monaco-vscode-files-service-override";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import { api, request } from "../../api/client";
import type { InventoryPageV1 } from "../../api/generated/types.gen";
import { getService } from "@codingame/monaco-vscode-api";
import { ISearchService } from "@codingame/monaco-vscode-api/vscode/vs/workbench/services/search/common/search.service";
import { SearchProviderType } from "@codingame/monaco-vscode-api/vscode/vs/workbench/services/search/common/search";
import { BaseFileSystemProvider } from "./baseFs";
import { createFsApi, type FsApi } from "./fsApi";
import { createRevisionHub } from "./revisionHub";
import type { RevisionSubscribe } from "./workspaceFs";
import { WorkspaceSearchProvider } from "./workspaceSearch";
import type { NamedSession } from "./sessionLocation";
import { registerLabelFormatters } from "./labels";
import type { SnapshotApi } from "./snapshotTree";
import { SnapshotFileSystemProvider } from "./snapshotFs";
import { WorkspaceFileSystemProvider } from "./workspaceFs";
import { watchWorkspaceRevisions } from "./workspaceWatch";

export const SNAPSHOT_SCHEME = "codespy-snapshot";
export const WORKSPACE_SCHEME = "codespy-workspace";
export const BASE_SCHEME = "codespy-base";
export const CONFIG_SCHEME = "codespy-config";
export const WORKSPACE_FILE = "/codespy.code-workspace";

export interface RealSession extends NamedSession {
  repositoryName: string;
  csrf: () => string;
}

function snapshotApi(s: RealSession): SnapshotApi {
  return {
    async inventory(cursor) {
      const q = new URLSearchParams({
        limit: "200",
        repository_id: s.repositoryId,
      });
      if (cursor) q.set("after", cursor);
      return request<InventoryPageV1>(
        `/snapshots/${s.snapshotId}/inventory?${q}`,
      );
    },
    async sourceText(fileId) {
      const view = await api.sourceView(s.repositoryId, s.snapshotId, fileId, {
        representation: "model_safe",
      });
      if (view.is_omitted || view.content_text == null)
        return { text: null, reason: view.omission_reason ?? "omitted" };
      return { text: view.content_text };
    },
  };
}

/**
 * Registers the snapshot (read-only) and the session workspace (editable) file systems and returns the workspace file
 * with a step to run after the workbench has initialised: asking for a service earlier would start the services
 * before their overrides are installed.
 */
export async function registerSessionFileSystems(
  s: RealSession,
  options: { workspaceFolderUri?: string } = {},
): Promise<{
  workspaceUri: URI;
  afterInitialize: () => Promise<void>;
  api: FsApi;
  subscribe: RevisionSubscribe;
}> {
  registerCustomProvider(
    SNAPSHOT_SCHEME,
    new SnapshotFileSystemProvider(snapshotApi(s), Date.now()),
  );
  const fsApi = createFsApi({ sessionId: s.sessionId, csrf: s.csrf });
  const subscribe = createRevisionHub(watchWorkspaceRevisions(s.sessionId));
  registerCustomProvider(BASE_SCHEME, new BaseFileSystemProvider(fsApi));
  registerCustomProvider(
    WORKSPACE_SCHEME,
    new WorkspaceFileSystemProvider(WORKSPACE_SCHEME, fsApi, subscribe),
  );
  const config = new InMemoryFileSystemProvider();
  await config.writeFile(
    URI.from({ scheme: CONFIG_SCHEME, path: WORKSPACE_FILE }),
    new TextEncoder().encode(
      JSON.stringify({
        folders: [
          {
            name: "Workspace",
            uri: options.workspaceFolderUri ?? `${WORKSPACE_SCHEME}:/`,
          },
          { name: "Snapshot (read-only)", uri: `${SNAPSHOT_SCHEME}:/` },
        ],
      }),
    ),
    { create: true, overwrite: true, unlock: false, atomic: false },
  );
  registerCustomProvider(CONFIG_SCHEME, config);
  return {
    api: fsApi,
    subscribe,
    workspaceUri: URI.from({ scheme: CONFIG_SCHEME, path: WORKSPACE_FILE }),
    afterInitialize: async () => {
      await registerLabelFormatters(SNAPSHOT_SCHEME, WORKSPACE_SCHEME, s);
      const search = await getService(ISearchService);
      const provider = new WorkspaceSearchProvider(WORKSPACE_SCHEME, fsApi);
      search.registerSearchResultProvider(
        WORKSPACE_SCHEME,
        SearchProviderType.text,
        provider,
      );
      search.registerSearchResultProvider(
        WORKSPACE_SCHEME,
        SearchProviderType.file,
        provider,
      );
    },
  };
}
