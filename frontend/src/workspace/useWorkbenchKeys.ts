import { useEffect, useRef } from "react";
import type { KeybindingRegistry, KeyContext } from "./keybindings";

const PARTS = [
  "activity",
  "sidebar",
  "editor",
  "agent",
  "panel",
  "status",
] as const;
export type WorkbenchPart = (typeof PARTS)[number];

function editable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) ||
    target.closest("[role='dialog']") !== null
  );
}

/** The part of the workbench that currently holds focus, if any. */
function currentPart(root: HTMLElement): WorkbenchPart | null {
  const active = document.activeElement;
  if (!active) return null;
  for (const part of PARTS) {
    const el = root.querySelector(`[data-part="${part}"]`);
    if (el && el.contains(active)) return part;
  }
  return null;
}

export function focusPart(root: HTMLElement, part: WorkbenchPart) {
  const el = root.querySelector<HTMLElement>(`[data-part="${part}"]`);
  if (!el) return;
  const first =
    part === "activity" ? el.querySelector<HTMLElement>("a[href]") : null;
  (first ?? el).focus();
}

export interface WorkbenchKeyState {
  sidebarVisible: boolean;
  panelVisible: boolean;
  agentAvailable: boolean;
  agentVisible: boolean;
  /** A source file is open (enables Go to symbol). */
  fileOpen: boolean;
}

/** What each command does; the keys come from the registry. Missing handlers are simply not bound. */
export type WorkbenchActions = Partial<Record<string, () => void>>;

/**
 * Workbench shortcuts, looked up in the keybinding registry (defaults plus the person's own keys).
 * F6 and Shift+F6 move between parts. Typing in fields and dialogs is never intercepted.
 */
export function useWorkbenchKeys(
  rootRef: { current: HTMLElement | null },
  registry: KeybindingRegistry,
  actions: WorkbenchActions,
  state: WorkbenchKeyState,
) {
  const actionsRef = useRef(actions);
  const stateRef = useRef(state);
  useEffect(() => {
    actionsRef.current = actions;
    stateRef.current = state;
  });
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const root = rootRef.current;
      if (!root) return;
      const current = stateRef.current;
      const target = event.target;
      const context: KeyContext = {
        editable: editable(target),
        dialog:
          target instanceof HTMLElement &&
          target.closest("[role='dialog']") !== null,
        agent: current.agentAvailable,
        file: current.fileOpen,
      };
      const id = registry.find(event, context);
      if (!id) return;
      if (id === "workbench.nextPart" || id === "workbench.previousPart") {
        const parts = PARTS.filter(
          (p) =>
            (p !== "sidebar" || current.sidebarVisible) &&
            (p !== "panel" || current.panelVisible) &&
            (p !== "agent" || (current.agentAvailable && current.agentVisible)),
        );
        const now = currentPart(root);
        const index = now ? parts.indexOf(now) : -1;
        const step = id === "workbench.previousPart" ? -1 : 1;
        event.preventDefault();
        focusPart(root, parts[(index + step + parts.length) % parts.length]);
        return;
      }
      const run = actionsRef.current[id];
      if (!run) return;
      event.preventDefault();
      run();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [rootRef, registry]);
}
