/**
 * The workbench's keyboard shortcuts in one place: a command id, its keys and when it applies.
 * The palette, the menus and the key handler all read from here, so a shortcut is defined once,
 * shown the same everywhere, and can be changed by the person (a harmless preference).
 */

/** What is true of the place a key was pressed. */
export interface KeyContext {
  /** The key went to a text field, a text area or an editable element (including inside a dialog). */
  editable: boolean;
  /** The key went to something inside a dialog. */
  dialog: boolean;
  /** An agent panel exists in this workbench. */
  agent: boolean;
  /** A source file is open. */
  file: boolean;
}

export interface BindingDefinition {
  id: string;
  /** One or more keys, each like "Mod+Shift+P" or "F6". Mod is Ctrl, or Cmd on a Mac. */
  keys: readonly string[];
  /** All must hold: a name of a `KeyContext` flag, or `!name` for its opposite. */
  when?: readonly string[];
}

export const DEFAULT_BINDINGS: readonly BindingDefinition[] = [
  { id: "view.toggleSidebar", keys: ["Mod+B"], when: ["!editable"] },
  { id: "view.togglePanel", keys: ["Mod+J"], when: ["!editable"] },
  { id: "view.toggleAgent", keys: ["Mod+Alt+B"], when: ["!editable", "agent"] },
  {
    id: "workbench.commandPalette",
    keys: ["Mod+Shift+P", "F1"],
    when: ["!dialog"],
  },
  { id: "file.quickOpen", keys: ["Mod+P"], when: ["!dialog"] },
  { id: "symbol.goto", keys: ["Mod+Shift+O"], when: ["!dialog", "file"] },
  { id: "search.find", keys: ["Mod+Shift+F"], when: ["!dialog"] },
  { id: "editor.split", keys: ["Mod+\\"], when: ["!dialog", "file"] },
  { id: "workbench.nextPart", keys: ["F6"], when: ["!dialog"] },
  { id: "workbench.previousPart", keys: ["Shift+F6"], when: ["!dialog"] },
];

interface Chord {
  mod: boolean;
  alt: boolean;
  shift: boolean;
  /** Lower-case letter or digit, or a named key such as "f6". */
  key: string;
}

/** Reads "Mod+Shift+P" into its parts; null when it is not a usable chord. */
export function parseKey(text: string): Chord | null {
  const parts = text
    .split("+")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return null;
  const chord: Chord = { mod: false, alt: false, shift: false, key: "" };
  for (const part of parts.slice(0, -1)) {
    const name = part.toLowerCase();
    if (name === "mod" || name === "ctrl" || name === "cmd" || name === "meta")
      chord.mod = true;
    else if (name === "alt" || name === "option") chord.alt = true;
    else if (name === "shift") chord.shift = true;
    else return null;
  }
  const last = parts[parts.length - 1]!.toLowerCase();
  if (["mod", "ctrl", "cmd", "meta", "alt", "option", "shift"].includes(last))
    return null;
  chord.key = last;
  return /^(?:[a-z0-9]|f(?:[1-9]|1[0-2])|\\|\/|,|\.|;|'|\[|\]|-|=|`|enter|escape|tab|space)$/.test(
    chord.key,
  )
    ? chord
    : null;
}

/** Whether a keyboard event is this chord. Mod matches Ctrl or Cmd; Alt and Shift must match exactly. */
export function chordMatches(event: KeyboardEvent, chord: Chord): boolean {
  if (chord.mod !== (event.ctrlKey || event.metaKey)) return false;
  if (chord.alt !== event.altKey || chord.shift !== event.shiftKey)
    return false;
  const name = event.key.toLowerCase();
  if (name === chord.key) return true;
  // With Alt held, letters arrive as other characters on some keyboards: use the physical key.
  return /^[a-z]$/.test(chord.key)
    ? event.code === `Key${chord.key.toUpperCase()}`
    : /^[0-9]$/.test(chord.key)
      ? event.code === `Digit${chord.key}`
      : false;
}

function holds(
  when: readonly string[] | undefined,
  context: KeyContext,
): boolean {
  return (when ?? []).every((term) => {
    const negated = term.startsWith("!");
    const name = (negated ? term.slice(1) : term) as keyof KeyContext;
    return negated ? !context[name] : Boolean(context[name]);
  });
}

export type Platform = "mac" | "other";

export function detectPlatform(): Platform {
  return typeof navigator !== "undefined" &&
    /Mac|iPhone|iPad/.test(navigator.platform)
    ? "mac"
    : "other";
}

/** A chord as the person reads it: "Ctrl+Shift+P", or "⌘⇧P" on a Mac. */
export function displayKey(
  key: string,
  platform: Platform = detectPlatform(),
): string {
  const chord = parseKey(key);
  if (!chord) return key;
  const name =
    chord.key.length === 1 ? chord.key.toUpperCase() : chord.key.toUpperCase();
  if (platform === "mac")
    return `${chord.mod ? "⌘" : ""}${chord.alt ? "⌥" : ""}${chord.shift ? "⇧" : ""}${name}`;
  return [
    chord.mod ? "Ctrl" : "",
    chord.alt ? "Alt" : "",
    chord.shift ? "Shift" : "",
    name,
  ]
    .filter(Boolean)
    .join("+");
}

export const OVERRIDES_KEY = "codespy.keybindings";

/** The person's own keys, by command id. Anything unusable is ignored; storage may be unavailable. */
export function loadOverrides(): Record<string, string[]> {
  try {
    const raw = JSON.parse(
      window.localStorage.getItem(OVERRIDES_KEY) ?? "{}",
    ) as unknown;
    if (typeof raw !== "object" || raw === null) return {};
    const out: Record<string, string[]> = {};
    for (const [id, value] of Object.entries(raw)) {
      const keys = (Array.isArray(value) ? value : [value]).filter(
        (k): k is string => typeof k === "string" && parseKey(k) !== null,
      );
      if (keys.length > 0) out[id] = keys;
    }
    return out;
  } catch {
    return {};
  }
}

export function saveOverrides(
  overrides: Record<string, readonly string[]>,
): void {
  try {
    window.localStorage.setItem(OVERRIDES_KEY, JSON.stringify(overrides));
  } catch {
    /* the change simply is not remembered */
  }
}

export class KeybindingRegistry {
  private readonly bindings: readonly BindingDefinition[];

  constructor(
    defaults: readonly BindingDefinition[] = DEFAULT_BINDINGS,
    overrides: Record<string, readonly string[]> = {},
  ) {
    this.bindings = defaults.map((binding) => {
      const mine = overrides[binding.id]?.filter((k) => parseKey(k) !== null);
      return mine && mine.length > 0 ? { ...binding, keys: mine } : binding;
    });
  }

  /** The command a key press runs in this context, if any. */
  find(event: KeyboardEvent, context: KeyContext): string | null {
    for (const binding of this.bindings) {
      if (!holds(binding.when, context)) continue;
      for (const key of binding.keys) {
        const chord = parseKey(key);
        if (chord && chordMatches(event, chord)) return binding.id;
      }
    }
    return null;
  }

  /** The keys for a command, as shown to the person ("Ctrl+P"), the first one if there are several. */
  display(
    id: string,
    platform: Platform = detectPlatform(),
  ): string | undefined {
    const binding = this.bindings.find((b) => b.id === id);
    return binding?.keys[0] ? displayKey(binding.keys[0], platform) : undefined;
  }

  keysFor(id: string): readonly string[] {
    return this.bindings.find((b) => b.id === id)?.keys ?? [];
  }

  /** Commands that would both run for the same key in the same place (an override can cause this). */
  conflicts(): { key: string; ids: string[] }[] {
    const byKey = new Map<string, BindingDefinition[]>();
    for (const binding of this.bindings)
      for (const key of binding.keys) {
        const chord = parseKey(key);
        if (!chord) continue;
        const normal = `${chord.mod ? "m" : ""}${chord.alt ? "a" : ""}${chord.shift ? "s" : ""}+${chord.key}`;
        byKey.set(normal, [...(byKey.get(normal) ?? []), binding]);
      }
    const out: { key: string; ids: string[] }[] = [];
    for (const [key, group] of byKey) {
      const clashing = group.filter((a, i) =>
        group.some(
          (b, j) =>
            i !== j &&
            JSON.stringify(a.when ?? []) === JSON.stringify(b.when ?? []),
        ),
      );
      if (clashing.length > 1)
        out.push({ key, ids: clashing.map((b) => b.id) });
    }
    return out;
  }
}
