import { describe, expect, it } from "vitest";
import {
  initialContent,
  loadInitial,
  PreferencesConflict,
  startSync,
  type PreferencesApi,
  type Stored,
} from "./sync";

function fakeApi(start: Record<string, Stored> = {}) {
  const store: Record<string, Stored> = {
    settings: { content: "", revision: 0 },
    keybindings: { content: "", revision: 0 },
    ...start,
  };
  const calls: string[] = [];
  const api: PreferencesApi = {
    async load(kind) {
      return store[kind];
    },
    async save(kind, content, base) {
      calls.push(`${kind}:${base}`);
      if (store[kind].revision !== base)
        throw new PreferencesConflict(store[kind]);
      store[kind] = { content, revision: base + 1 };
      return store[kind];
    },
  };
  return { api, store, calls };
}

function rig(options: {
  api: PreferencesApi;
  revision: number;
  initial?: string;
}) {
  let text = options.initial ?? "{}";
  let fire: () => void = () => {};
  const timers: (() => void)[] = [];
  const errors: unknown[] = [];
  const sync = startSync({
    api: options.api,
    kind: "settings",
    revision: options.revision,
    initial: options.initial ?? "{}",
    watch: (cb) => {
      fire = cb;
      return () => {};
    },
    read: async () => text,
    setTimer: (fn) => (timers.push(fn), timers.length),
    clearTimer: (h) => {
      timers[(h as number) - 1] = () => {};
    },
    onError: (e) => errors.push(e),
  });
  return {
    sync,
    errors,
    edit: (next: string) => {
      text = next;
      fire();
    },
    settle: async () => {
      await sync.flush();
    },
  };
}

describe("preference sync", () => {
  it("starts the editor from the stored text, or an empty file", async () => {
    expect(initialContent("settings", { content: "", revision: 0 })).toBe("{}");
    expect(initialContent("keybindings", { content: "  ", revision: 0 })).toBe(
      "[]",
    );
    expect(
      initialContent("settings", { content: '{"a":1}', revision: 3 }),
    ).toBe('{"a":1}');
    const { api } = fakeApi({ settings: { content: '{"a":1}', revision: 2 } });
    expect((await loadInitial(api)).settings.revision).toBe(2);
    const broken: PreferencesApi = {
      load: async () => Promise.reject(new Error("down")),
      save: async () => Promise.reject(new Error("down")),
    };
    const offline = await loadInitial(broken);
    expect(offline.offline).toBe(true);
    expect(offline.settings.revision).toBe(-1);
  });

  it("saves once after the file settles, on the revision it started from", async () => {
    const { api, store, calls } = fakeApi();
    const r = rig({ api, revision: 0 });
    r.edit('{"a":1}');
    r.edit('{"a":2}');
    await r.settle();
    expect(calls).toEqual(["settings:0"]);
    expect(store.settings).toEqual({ content: '{"a":2}', revision: 1 });
    r.edit('{"a":3}');
    await r.settle();
    expect(calls).toEqual(["settings:0", "settings:1"]);
  });

  it("the delay timer is what triggers the save", async () => {
    const { api, calls } = fakeApi();
    let text = "{}";
    let fire: () => void = () => {};
    const timers: (() => void)[] = [];
    const sync = startSync({
      api,
      kind: "settings",
      revision: 0,
      initial: "{}",
      watch: (cb) => ((fire = cb), () => {}),
      read: async () => text,
      setTimer: (fn) => (timers.push(fn), timers.length),
      clearTimer: () => {},
    });
    text = '{"a":1}';
    fire();
    expect(calls).toEqual([]); // nothing until the delay passes
    timers[0]();
    await sync.flush();
    expect(calls).toEqual(["settings:0"]);
  });

  it("does not save a file that is the same as what is stored, or when the server could not be reached", async () => {
    const { api, calls } = fakeApi();
    const same = rig({ api, revision: 0, initial: "{}" });
    same.edit("{}");
    await same.settle();
    const offline = rig({ api, revision: -1 });
    offline.edit('{"a":1}');
    await offline.settle();
    expect(calls).toEqual([]);
  });

  it("a save that lost to another tab is retried once on the newer revision", async () => {
    const { api, store, calls } = fakeApi({
      settings: { content: '{"other":true}', revision: 5 },
    });
    const r = rig({ api, revision: 2 });
    r.edit('{"mine":true}');
    await r.settle();
    expect(calls).toEqual(["settings:2", "settings:5"]);
    expect(store.settings).toEqual({ content: '{"mine":true}', revision: 6 });
    expect(r.errors).toEqual([]);
  });

  it("reports a failed save without stopping later saves", async () => {
    let fail = true;
    const api: PreferencesApi = {
      load: async () => ({ content: "", revision: 0 }),
      save: async (_k, content, base) => {
        if (fail) throw new Error("500");
        return { content, revision: base + 1 };
      },
    };
    const r = rig({ api, revision: 0 });
    r.edit('{"a":1}');
    await r.settle();
    expect(r.errors).toHaveLength(1);
    fail = false;
    r.edit('{"a":2}');
    await r.settle();
    expect(r.errors).toHaveLength(1);
  });
});
