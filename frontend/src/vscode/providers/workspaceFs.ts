import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import {
  Disposable,
  toDisposable,
} from "@codingame/monaco-vscode-api/vscode/vs/base/common/lifecycle";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import {
  FileChangeType,
  FileSystemProviderCapabilities,
  FileType,
  type IFileChange,
  type IFileDeleteOptions,
  type IFileOverwriteOptions,
  type IFileSystemProviderWithFileFolderCopyCapability,
  type IFileSystemProviderWithFileReadWriteCapability,
  type IFileWriteOptions,
  type IStat,
} from "@codingame/monaco-vscode-api/vscode/vs/platform/files/common/files";
import { FsHttpError, toApiPath, type FsApi } from "./fsApi";
import { toProviderError } from "./fsErrors";

/** The changed paths of one `workspace.revision` event, and the callback that receives them. */
export type RevisionSubscribe = (
  onChanged: (paths: readonly string[]) => void,
) => () => void;

const MAX_WATCH_PATHS = 200;

/**
 * The session's editable workspace as a VS Code file system (plan section 8).
 *
 * `mtime` is not the server's: VS Code treats a newer `mtime` as "the file changed on disk". The server only
 * knows content hashes, so this provider gives each distinct hash the time it was first seen; a file nobody
 * changed keeps its `mtime` however many other files change, and a changed one gets a new `mtime`, which is
 * what makes VS Code's own Compare / Overwrite flow appear. `If-Match` is the backstop that cannot be skipped.
 */
export class WorkspaceFileSystemProvider
  extends Disposable
  implements
    IFileSystemProviderWithFileReadWriteCapability,
    IFileSystemProviderWithFileFolderCopyCapability
{
  readonly capabilities =
    FileSystemProviderCapabilities.FileReadWrite |
    FileSystemProviderCapabilities.PathCaseSensitive |
    FileSystemProviderCapabilities.FileFolderCopy;
  private readonly _onDidChangeCapabilities = this._register(
    new Emitter<void>(),
  );
  readonly onDidChangeCapabilities = this._onDidChangeCapabilities.event;
  private readonly _onDidChangeFile = this._register(
    new Emitter<readonly IFileChange[]>(),
  );
  readonly onDidChangeFile = this._onDidChangeFile.event;

  /** The hash each file had when this provider last read or wrote it. */
  private readonly hashes = new Map<string, string>();
  private readonly seen = new Map<string, number>(); // hash -> first seen (ms)
  private readonly known = new Set<string>(); // paths known to exist

  constructor(
    private readonly scheme: string,
    private readonly api: FsApi,
    subscribe?: RevisionSubscribe,
    private readonly now: () => number = Date.now,
  ) {
    super();
    if (subscribe) {
      const stop = subscribe((paths) => void this.revision(paths));
      this._register(toDisposable(stop));
    }
  }

  private path(resource: URI): string {
    return toApiPath(resource.path);
  }

  private uri(resource: URI, path: string): URI {
    return resource.with({ path: path === "." ? "/" : `/${path}` });
  }

  private mtimeFor(hash: string | null): number {
    if (hash === null) return this.now();
    let at = this.seen.get(hash);
    if (at === undefined) {
      at = this.now();
      this.seen.set(hash, at);
    }
    return at;
  }

  private remember(path: string, hash: string | null) {
    this.known.add(path);
    if (hash !== null) {
      this.hashes.set(path, hash);
      this.mtimeFor(hash);
    }
  }

  private forget(path: string) {
    for (const map of [this.hashes]) {
      for (const key of [...map.keys()])
        if (key === path || key.startsWith(path + "/")) map.delete(key);
    }
    for (const key of [...this.known])
      if (key === path || key.startsWith(path + "/")) this.known.delete(key);
  }

  watch() {
    return toDisposable(() => {});
  }

  async stat(resource: URI): Promise<IStat> {
    const path = this.path(resource);
    try {
      const s = await this.api.stat(path);
      this.remember(path, s.hash);
      const mtime = this.mtimeFor(s.hash ?? `dir:${path}`);
      return {
        type: s.type === "file" ? FileType.File : FileType.Directory,
        ctime: mtime,
        mtime,
        size: s.size,
      };
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async readdir(resource: URI): Promise<[string, FileType][]> {
    const path = this.path(resource);
    try {
      const entries = await this.api.dir(path);
      const prefix = path === "." ? "" : path + "/";
      this.known.add(path);
      for (const entry of entries) {
        this.remember(prefix + entry.name, entry.hash);
      }
      return entries.map((e): [string, FileType] => [
        e.name,
        e.type === "file" ? FileType.File : FileType.Directory,
      ]);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async readFile(resource: URI): Promise<Uint8Array> {
    const path = this.path(resource);
    try {
      const { data, hash } = await this.api.read(path);
      this.remember(path, hash);
      return data;
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async writeFile(
    resource: URI,
    content: Uint8Array,
    opts: IFileWriteOptions,
  ): Promise<void> {
    const path = this.path(resource);
    const based = this.hashes.get(path);
    try {
      // A file this provider has read is saved against that hash; a new one is created, never overwritten blindly.
      const saved = await this.api.write(path, content, {
        create: opts.create,
        overwrite: opts.overwrite,
        ifMatch: opts.create && !opts.overwrite ? null : (based ?? null),
      });
      this.remember(path, saved.hash);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async mkdir(resource: URI): Promise<void> {
    const path = this.path(resource);
    try {
      await this.api.mkdir(path);
      this.known.add(path);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async delete(resource: URI, opts: IFileDeleteOptions): Promise<void> {
    const path = this.path(resource);
    try {
      await this.api.remove(path, opts.recursive);
      this.forget(path);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async rename(from: URI, to: URI, opts: IFileOverwriteOptions): Promise<void> {
    const source = this.path(from);
    try {
      await this.api.rename(source, this.path(to), opts.overwrite);
      this.forget(source);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async copy(from: URI, to: URI, opts: IFileOverwriteOptions): Promise<void> {
    try {
      await this.api.copy(this.path(from), this.path(to), opts.overwrite);
    } catch (e) {
      throw toProviderError(e);
    }
  }

  /** What changed in the workspace: classify each path against what this provider knew, then tell VS Code. */
  private async revision(paths: readonly string[]) {
    const changes: IFileChange[] = [];
    for (const path of paths.slice(0, MAX_WATCH_PATHS)) {
      const resource = URI.from({
        scheme: this.scheme,
        path: path === "." ? "/" : `/${path}`,
      });
      const wasKnown = this.known.has(path);
      try {
        const s = await this.api.stat(path);
        this.remember(path, s.hash);
        changes.push({
          type: wasKnown ? FileChangeType.UPDATED : FileChangeType.ADDED,
          resource,
        });
      } catch (e) {
        if (e instanceof FsHttpError && e.status === 404) {
          this.forget(path);
          changes.push({ type: FileChangeType.DELETED, resource });
        }
      }
    }
    if (changes.length) this._onDidChangeFile.fire(changes);
  }
}
