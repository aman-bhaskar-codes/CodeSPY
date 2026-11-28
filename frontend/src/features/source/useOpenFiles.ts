import { create } from "zustand";

export interface OpenFile {
  fileId: string;
  path: string;
}

/** A request to show a line of a file; `seq` makes asking for the same line twice work. */
export interface Reveal {
  fileId: string;
  line: number;
  seq: number;
}

interface OpenFiles {
  files: OpenFile[];
  activeId: string | null;
  reveal: Reveal | null;
  /** Open (or switch to) a file, optionally scrolled to a 1-based line. */
  open: (file: OpenFile, line?: number) => void;
  close: (fileId: string) => void;
  reset: () => void;
}

export const useOpenFiles = create<OpenFiles>((set, get) => ({
  files: [],
  activeId: null,
  reveal: null,
  open: (file, line) => {
    const known = get().files.some((f) => f.fileId === file.fileId);
    set({
      files: known ? get().files : [...get().files, file],
      activeId: file.fileId,
      reveal: line
        ? { fileId: file.fileId, line, seq: (get().reveal?.seq ?? 0) + 1 }
        : get().reveal,
    });
  },
  close: (fileId) => {
    const files = get().files.filter((f) => f.fileId !== fileId);
    const closing = get().activeId === fileId;
    const index = get().files.findIndex((f) => f.fileId === fileId);
    set({
      files,
      activeId: closing
        ? (files[Math.min(index, files.length - 1)]?.fileId ?? null)
        : get().activeId,
    });
  },
  reset: () => set({ files: [], activeId: null, reveal: null }),
}));
