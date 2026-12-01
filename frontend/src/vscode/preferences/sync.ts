/**
 * Keeps the person's settings and keybindings on the server (VSC-10). Pure logic: the editor's files and the HTTP calls
 * are passed in, so it is tested without a workbench.
 */

export type Kind = "settings" | "keybindings";

export interface Stored {
  content: string;
  revision: number;
}

export class PreferencesConflict extends Error {
  constructor(readonly current: Stored) {
    super("preferences_conflict");
  }
}

export interface PreferencesApi {
  load(kind: Kind): Promise<Stored>;
  /** Throws `PreferencesConflict` (HTTP 409) when the stored revision is not `base`. */
  save(kind: Kind, content: string, base: number): Promise<Stored>;
}

const EMPTY: Record<Kind, string> = { settings: "{}", keybindings: "[]" };

/** What the editor starts with: the stored text, or an empty file; a failed load leaves the browser's defaults. */
export async function loadInitial(
  api: PreferencesApi,
): Promise<{ settings: Stored; keybindings: Stored; offline: boolean }> {
  try {
    const [settings, keybindings] = await Promise.all([
      api.load("settings"),
      api.load("keybindings"),
    ]);
    return { settings, keybindings, offline: false };
  } catch {
    return {
      settings: { content: "", revision: -1 },
      keybindings: { content: "", revision: -1 },
      offline: true,
    };
  }
}

export function initialContent(kind: Kind, stored: Stored): string {
  return stored.content.trim() ? stored.content : EMPTY[kind];
}

export interface SyncOptions {
  api: PreferencesApi;
  kind: Kind;
  /** The revision the editor was started from; -1 means the server could not be reached, so nothing is saved. */
  revision: number;
  /** The stored text the editor started with, so an unchanged file is not saved back. */
  initial: string;
  /** Called with the file's text whenever it changes; returns a function that stops listening. */
  watch(onChange: () => void): () => void;
  read(): Promise<string>;
  delayMs?: number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
  onError?: (error: unknown) => void;
}

/** Saves after the file settles. A save that lost to another tab is retried once on the newer revision (last writer wins). */
export function startSync(options: SyncOptions): {
  stop(): void;
  flush(): Promise<void>;
} {
  const delay = options.delayMs ?? 1000;
  const setTimer = options.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
  const clearTimer =
    options.clearTimer ??
    ((h) => clearTimeout(h as ReturnType<typeof setTimeout>));
  let revision = options.revision;
  let saved = options.initial;
  let timer: unknown = null;
  let running: Promise<void> = Promise.resolve();

  const save = async () => {
    if (revision < 0) return;
    const text = await options.read();
    if (text === saved) return;
    try {
      let result: Stored;
      try {
        result = await options.api.save(options.kind, text, revision);
      } catch (error) {
        if (!(error instanceof PreferencesConflict)) throw error;
        result = await options.api.save(
          options.kind,
          text,
          error.current.revision,
        );
      }
      revision = result.revision;
      saved = text;
    } catch (error) {
      options.onError?.(error);
    }
  };

  const stopWatching = options.watch(() => {
    if (timer !== null) clearTimer(timer);
    timer = setTimer(() => {
      timer = null;
      running = running.then(save);
    }, delay);
  });

  return {
    stop() {
      stopWatching();
      if (timer !== null) clearTimer(timer);
    },
    async flush() {
      if (timer !== null) {
        clearTimer(timer);
        timer = null;
      }
      running = running.then(save);
      await running;
    },
  };
}
