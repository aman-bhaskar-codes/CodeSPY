import { create } from "zustand";

export interface OpenFile {
  fileId: string;
  path: string;
}

/** An editor group: 0 is the left (or only) one, 1 the split on the right. */
export type Group = 0 | 1;

/** A request to show a line of a file; `seq` makes asking for the same line twice work. */
export interface Reveal {
  fileId: string;
  line: number;
  seq: number;
  group: Group;
}

interface OpenFiles {
  files: OpenFile[];
  /** The file shown in the left group. */
  activeId: string | null;
  /** The file shown in the right group, when the editor is split. */
  splitId: string | null;
  /** The group that has the keyboard: new files open in it. */
  focus: Group;
  reveal: Reveal | null;
  /** Open (or switch to) a file in the focused group, optionally scrolled to a 1-based line. */
  open: (file: OpenFile, line?: number) => void;
  close: (fileId: string) => void;
  /** Split the editor, showing the focused file on the right; or close the split. */
  toggleSplit: () => void;
  setFocus: (group: Group) => void;
  /** Move a tab to the place of another one. */
  move: (fromId: string, toId: string) => void;
  /** Split with a given file on the right (dropping a tab on the editor). */
  openInSplit: (fileId: string) => void;
  reset: () => void;
}

/** The file of the group that has the keyboard. */
export function focusedFileId(s: {
  activeId: string | null;
  splitId: string | null;
  focus: Group;
}): string | null {
  return s.focus === 1 && s.splitId ? s.splitId : s.activeId;
}

export const useOpenFiles = create<OpenFiles>((set, get) => ({
  files: [],
  activeId: null,
  splitId: null,
  focus: 0,
  reveal: null,
  open: (file, line) => {
    const state = get();
    const known = state.files.some((f) => f.fileId === file.fileId);
    const group: Group = state.focus === 1 && state.splitId ? 1 : 0;
    set({
      files: known ? state.files : [...state.files, file],
      ...(group === 1 ? { splitId: file.fileId } : { activeId: file.fileId }),
      reveal: line
        ? {
            fileId: file.fileId,
            line,
            seq: (state.reveal?.seq ?? 0) + 1,
            group,
          }
        : state.reveal,
    });
  },
  close: (fileId) => {
    const state = get();
    const files = state.files.filter((f) => f.fileId !== fileId);
    const index = state.files.findIndex((f) => f.fileId === fileId);
    const neighbour = files[Math.min(index, files.length - 1)]?.fileId ?? null;
    let activeId = state.activeId === fileId ? neighbour : state.activeId;
    let splitId = state.splitId === fileId ? neighbour : state.splitId;
    if (files.length === 0) {
      activeId = null;
      splitId = null;
    }
    // A split that now shows nothing, or only what the left shows again, is closed.
    if (splitId === null) set({ focus: 0 });
    set({ files, activeId, splitId });
  },
  toggleSplit: () => {
    const state = get();
    if (state.splitId) set({ splitId: null, focus: 0 });
    else if (state.activeId) set({ splitId: state.activeId, focus: 1 });
  },
  openInSplit: (fileId) => {
    if (get().files.some((f) => f.fileId === fileId))
      set({ splitId: fileId, focus: 1 });
  },
  setFocus: (group) => {
    if (group === 1 && !get().splitId) return;
    set({ focus: group });
  },
  move: (fromId, toId) => {
    const files = [...get().files];
    const from = files.findIndex((f) => f.fileId === fromId);
    const to = files.findIndex((f) => f.fileId === toId);
    if (from < 0 || to < 0 || from === to) return;
    files.splice(to, 0, files.splice(from, 1)[0]!);
    set({ files });
  },
  reset: () =>
    set({
      files: [],
      activeId: null,
      splitId: null,
      focus: 0,
      reveal: null,
    }),
}));
