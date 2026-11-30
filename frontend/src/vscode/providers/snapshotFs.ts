import { Emitter } from "@codingame/monaco-vscode-api/vscode/vs/base/common/event";
import {
  Disposable,
  toDisposable,
} from "@codingame/monaco-vscode-api/vscode/vs/base/common/lifecycle";
import type { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import {
  FileSystemProviderCapabilities,
  FileSystemProviderError,
  FileSystemProviderErrorCode,
  FileType,
  type IFileSystemProviderWithFileReadWriteCapability,
  type IStat,
} from "@codingame/monaco-vscode-api/vscode/vs/platform/files/common/files";
import { toApiPath } from "./fsApi";
import {
  buildTree,
  loadInventory,
  lookup,
  SnapshotTooLargeError,
  type SnapshotApi,
  type TreeNode,
} from "./snapshotTree";

export const SNAPSHOT_READONLY_MESSAGE =
  "This is a read-only snapshot of the repository. Open it for editing to change files.";

function denied(): never {
  throw FileSystemProviderError.create(
    SNAPSHOT_READONLY_MESSAGE,
    FileSystemProviderErrorCode.NoPermissions,
  );
}

/**
 * A repository snapshot as a read-only VS Code file system (plan section 8). Source text comes from the
 * source-view route in its model-safe representation, so what the editor shows is what the product's
 * privacy policy lets anyone see; the inventory gives names, sizes and hashes. Immutable, so nothing is watched
 * and the tree is loaded once.
 */
export class SnapshotFileSystemProvider
  extends Disposable
  implements IFileSystemProviderWithFileReadWriteCapability
{
  readonly capabilities =
    FileSystemProviderCapabilities.FileReadWrite |
    FileSystemProviderCapabilities.PathCaseSensitive |
    FileSystemProviderCapabilities.Readonly;
  readonly readOnlyMessage = { value: SNAPSHOT_READONLY_MESSAGE };
  private readonly _onDidChangeCapabilities = this._register(
    new Emitter<void>(),
  );
  readonly onDidChangeCapabilities = this._onDidChangeCapabilities.event;
  private readonly _onDidChangeFile = this._register(new Emitter<never>());
  readonly onDidChangeFile = this._onDidChangeFile.event;
  private tree: Promise<TreeNode> | null = null;

  constructor(
    private readonly api: SnapshotApi,
    private readonly snapshotTime: number = 0,
  ) {
    super();
  }

  private root(): Promise<TreeNode> {
    this.tree ??= loadInventory(this.api).then(buildTree);
    this.tree.catch(() => {
      this.tree = null; // a failed load is retried by the next call
    });
    return this.tree;
  }

  private async node(resource: URI): Promise<TreeNode> {
    try {
      const found = lookup(await this.root(), toApiPath(resource.path));
      if (!found)
        throw FileSystemProviderError.create(
          "not found",
          FileSystemProviderErrorCode.FileNotFound,
        );
      return found;
    } catch (e) {
      if (e instanceof SnapshotTooLargeError)
        throw FileSystemProviderError.create(
          "This snapshot has too many files to browse",
          FileSystemProviderErrorCode.Unavailable,
        );
      throw e;
    }
  }

  watch() {
    return toDisposable(() => {});
  }

  async stat(resource: URI): Promise<IStat> {
    const node = await this.node(resource);
    if (node.kind === "directory")
      return {
        type: FileType.Directory,
        ctime: this.snapshotTime,
        mtime: this.snapshotTime,
        size: 0,
        permissions: 1,
      };
    return {
      type: FileType.File,
      ctime: this.snapshotTime,
      mtime: this.snapshotTime,
      size: node.file.size_bytes,
      permissions: 1, // FilePermission.Readonly
    };
  }

  async readdir(resource: URI): Promise<[string, FileType][]> {
    const node = await this.node(resource);
    if (node.kind !== "directory")
      throw FileSystemProviderError.create(
        "not a directory",
        FileSystemProviderErrorCode.FileNotADirectory,
      );
    return [...node.children.entries()]
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
      .map(([name, child]): [string, FileType] => [
        name,
        child.kind === "file" ? FileType.File : FileType.Directory,
      ]);
  }

  async readFile(resource: URI): Promise<Uint8Array> {
    const node = await this.node(resource);
    if (node.kind !== "file")
      throw FileSystemProviderError.create(
        "is a directory",
        FileSystemProviderErrorCode.FileIsADirectory,
      );
    const { text, reason } = await this.api.sourceText(node.file.id);
    if (text === null)
      throw FileSystemProviderError.create(
        `This file is not shown (${reason ?? "omitted"})`,
        FileSystemProviderErrorCode.NoPermissions,
      );
    return new TextEncoder().encode(text);
  }

  async writeFile(): Promise<void> {
    denied();
  }
  async mkdir(): Promise<void> {
    denied();
  }
  async delete(): Promise<void> {
    denied();
  }
  async rename(): Promise<void> {
    denied();
  }
}
