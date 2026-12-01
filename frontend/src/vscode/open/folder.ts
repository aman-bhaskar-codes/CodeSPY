import type { ZipInput } from "./zip";

/** The admission policy's limits, so the browser stops before the server would. */
export const MAX_ENTRIES = 10_000;
export const MAX_ARCHIVE_BYTES = 100 * 1024 * 1024;
const MAX_FILE_BYTES = 8 * 1024 * 1024;

/** Directories never worth uploading: the server marks them ineligible anyway, and they are the bulk of most folders. */
const SKIP_DIRECTORIES = new Set([
  ".git",
  "node_modules",
  ".venv",
  "venv",
  "__pycache__",
  ".mypy_cache",
  ".pytest_cache",
]);
const SKIP_FILES = new Set([".DS_Store", "Thumbs.db"]);

export interface PickedFile {
  /** Path relative to the picked folder, forward slashes. */
  path: string;
  read(): Promise<Uint8Array>;
  size: number;
}

export interface FolderSelection {
  name: string;
  files: PickedFile[];
  skipped: {
    path: string;
    reason: "skipped_directory" | "too_large" | "too_many";
  }[];
}

export class FolderTooLargeError extends Error {
  constructor(readonly reason: "entries" | "bytes") {
    super(
      reason === "entries"
        ? "The folder has more files than one upload allows"
        : "The folder is larger than one upload allows",
    );
  }
}

export function skippedByName(path: string): boolean {
  const parts = path.split("/");
  return (
    parts.slice(0, -1).some((p) => SKIP_DIRECTORIES.has(p)) ||
    SKIP_FILES.has(parts[parts.length - 1])
  );
}

/** Applies the skip rules and limits to a flat list (a folder input's files, or a walked directory). */
export function select(
  name: string,
  all: readonly PickedFile[],
): FolderSelection {
  const files: PickedFile[] = [];
  const skipped: FolderSelection["skipped"] = [];
  let total = 0;
  for (const file of all) {
    if (skippedByName(file.path)) {
      skipped.push({ path: file.path, reason: "skipped_directory" });
      continue;
    }
    if (file.size > MAX_FILE_BYTES) {
      skipped.push({ path: file.path, reason: "too_large" });
      continue;
    }
    if (files.length >= MAX_ENTRIES) throw new FolderTooLargeError("entries");
    total += file.size;
    if (total > MAX_ARCHIVE_BYTES) throw new FolderTooLargeError("bytes");
    files.push(file);
  }
  return { name, files, skipped };
}

/** Walks a directory handle from `showDirectoryPicker` (Chrome, Edge). */
export async function walk(
  handle: FileSystemDirectoryHandle,
): Promise<FolderSelection> {
  const all: PickedFile[] = [];
  async function visit(dir: FileSystemDirectoryHandle, prefix: string) {
    // The handle's own iterator: names are never joined into a path before the skip rules have seen them.
    for await (const [name, child] of dir as unknown as AsyncIterable<
      [string, FileSystemHandle]
    >) {
      if (child.kind === "directory") {
        if (SKIP_DIRECTORIES.has(name)) continue;
        await visit(child as FileSystemDirectoryHandle, `${prefix}${name}/`);
      } else {
        const file = await (child as FileSystemFileHandle).getFile();
        all.push({
          path: `${prefix}${name}`,
          size: file.size,
          read: async () => new Uint8Array(await file.arrayBuffer()),
        });
        if (all.length > MAX_ENTRIES * 2)
          throw new FolderTooLargeError("entries");
      }
    }
  }
  await visit(handle, "");
  return select(handle.name, all);
}

/** From a `<input type=file webkitdirectory>` list (other browsers): the first path segment is the folder's name. */
export function fromFileList(
  files: FileList | readonly File[],
): FolderSelection {
  const list = Array.from(files);
  const first =
    (list[0] as (File & { webkitRelativePath?: string }) | undefined)
      ?.webkitRelativePath ?? "";
  const name = first.split("/")[0] || "folder";
  const all = list.map((file): PickedFile => {
    const relative =
      (file as File & { webkitRelativePath?: string }).webkitRelativePath ??
      file.name;
    return {
      path: relative.split("/").slice(1).join("/") || file.name,
      size: file.size,
      read: async () => new Uint8Array(await file.arrayBuffer()),
    };
  });
  return select(name, all);
}

export async function toZipInputs(
  selection: FolderSelection,
): Promise<ZipInput[]> {
  const inputs: ZipInput[] = [];
  for (const file of selection.files)
    inputs.push({ path: file.path, data: await file.read() });
  return inputs;
}
