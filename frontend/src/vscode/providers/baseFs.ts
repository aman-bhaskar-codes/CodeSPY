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
import { toApiPath, type FsApi } from "./fsApi";
import { toProviderError } from "./fsErrors";

export const BASE_READONLY_MESSAGE =
  "This is the file as it was when the session started; it cannot be changed.";

/**
 * The files of the snapshot the session started from, read-only, at `codespy-base:` URIs. It is the left side of a diff and
 * what quick diff in the gutter compares against; a directory listing is not offered.
 */
export class BaseFileSystemProvider
  extends Disposable
  implements IFileSystemProviderWithFileReadWriteCapability
{
  readonly capabilities =
    FileSystemProviderCapabilities.FileReadWrite |
    FileSystemProviderCapabilities.PathCaseSensitive |
    FileSystemProviderCapabilities.Readonly;
  private readonly _onDidChangeCapabilities = this._register(
    new Emitter<void>(),
  );
  readonly onDidChangeCapabilities = this._onDidChangeCapabilities.event;
  private readonly _onDidChangeFile = this._register(new Emitter<never>());
  readonly onDidChangeFile = this._onDidChangeFile.event;

  constructor(private readonly api: FsApi) {
    super();
  }

  watch() {
    return toDisposable(() => {});
  }

  async readFile(resource: URI): Promise<Uint8Array> {
    try {
      return (await this.api.base(toApiPath(resource.path))).data;
    } catch (e) {
      throw toProviderError(e);
    }
  }

  async stat(resource: URI): Promise<IStat> {
    const data = await this.readFile(resource);
    return {
      type: FileType.File,
      ctime: 0,
      mtime: 0,
      size: data.length,
      permissions: 1,
    };
  }

  async readdir(): Promise<[string, FileType][]> {
    throw FileSystemProviderError.create(
      "not listed",
      FileSystemProviderErrorCode.NoPermissions,
    );
  }

  private denied(): never {
    throw FileSystemProviderError.create(
      BASE_READONLY_MESSAGE,
      FileSystemProviderErrorCode.NoPermissions,
    );
  }
  async writeFile(): Promise<void> {
    this.denied();
  }
  async mkdir(): Promise<void> {
    this.denied();
  }
  async delete(): Promise<void> {
    this.denied();
  }
  async rename(): Promise<void> {
    this.denied();
  }
}
