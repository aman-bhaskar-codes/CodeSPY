import { Event } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import type {
  IStorageDatabase,
  IUpdateRequest,
} from "@codingame/monaco-vscode-api/vscode/vs/base/parts/storage/common/storage";
import { StorageScope } from "@codingame/monaco-vscode-api/vscode/vs/platform/storage/common/storage";
import type { DatabaseFactories } from "@codingame/monaco-vscode-storage-service-override";

/**
 * The browser may keep presentation and harmless state only (UX-CONTRACT: no source, queries, prompts or
 * memory text in browser storage). Everything the workbench stores goes through a database; this one
 * writes through only the keys on the allowlist and keeps every other key in memory for the session, so
 * search history, Find widget history and editor text never reach `localStorage` or IndexedDB.
 */
export const PERSISTED_PREFIXES: readonly string[] = [
  "workbench.activity.",
  "workbench.sidebar.",
  "workbench.auxiliarybar.",
  "workbench.panel.",
  "workbench.statusbar.",
  "workbench.layout.",
  "workbench.zenmode.",
  "workbench.explorer.",
  "workbench.scm.",
  "workbench.theme",
  "workbench.productIconTheme",
  "themeUpdatedNotificationShown",
];

export function isPersisted(key: string): boolean {
  return PERSISTED_PREFIXES.some((prefix) => key.startsWith(prefix));
}

export class AllowlistStorageDatabase implements IStorageDatabase {
  readonly onDidChangeItemsExternal = Event.None;
  constructor(private readonly slot: string) {}

  private read(): Map<string, string> {
    try {
      const raw = window.localStorage.getItem(this.slot);
      return new Map(raw ? (JSON.parse(raw) as [string, string][]) : []);
    } catch {
      return new Map();
    }
  }

  async getItems(): Promise<Map<string, string>> {
    return this.read();
  }

  async updateItems(request: IUpdateRequest): Promise<void> {
    const kept = this.read();
    request.insert?.forEach((value, key) => {
      if (isPersisted(key)) kept.set(key, value);
    });
    request.delete?.forEach((key) => kept.delete(key));
    try {
      window.localStorage.setItem(this.slot, JSON.stringify([...kept]));
    } catch {
      /* storage unavailable: nothing is remembered, nothing breaks */
    }
  }

  async optimize(): Promise<void> {}
  async close(): Promise<void> {}
}

/** Database factories for the application, profile and workspace scopes. */
export const databaseFactories: DatabaseFactories = {
  [StorageScope.APPLICATION]: () => new AllowlistStorageDatabase("codespy.state.application"),
  [StorageScope.PROFILE]: () => new AllowlistStorageDatabase("codespy.state.profile"),
  [StorageScope.WORKSPACE]: () => new AllowlistStorageDatabase("codespy.state.workspace"),
};
