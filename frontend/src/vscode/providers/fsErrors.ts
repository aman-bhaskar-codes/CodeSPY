import {
  FileSystemProviderError,
  FileSystemProviderErrorCode,
} from "@codingame/monaco-vscode-api/vscode/vs/platform/files/common/files";
import { FsHttpError } from "./fsApi";

/** The message VS Code's conflict flow shows when a save loses to another writer. */
export const CHANGED_MESSAGE =
  "The file was changed by the agent or another tab";

/** HTTP answer to provider error code (plan section 8.3). */
export function errorCodeFor(
  status: number,
  code: string,
): FileSystemProviderErrorCode {
  if (status === 404) return FileSystemProviderErrorCode.FileNotFound;
  if (status === 409) {
    if (code === "is_a_directory")
      return FileSystemProviderErrorCode.FileIsADirectory;
    if (code === "file_exists" || code === "directory_not_empty")
      return FileSystemProviderErrorCode.FileExists;
    return FileSystemProviderErrorCode.Unavailable;
  }
  if (status === 412) return FileSystemProviderErrorCode.Unavailable;
  if (status === 403) return FileSystemProviderErrorCode.NoPermissions;
  // VS Code has a wording and a flow of its own for a file it was refused for size.
  if (status === 413) return FileSystemProviderErrorCode.FileTooLarge;
  if (status === 422)
    return code === "not_a_directory"
      ? FileSystemProviderErrorCode.FileNotADirectory
      : code === "not_a_file"
        ? FileSystemProviderErrorCode.FileIsADirectory
        : FileSystemProviderErrorCode.NoPermissions;
  return FileSystemProviderErrorCode.Unavailable;
}

export function messageFor(status: number, code: string): string {
  if (status === 412 || code === "workspace_conflict") return CHANGED_MESSAGE;
  if (status === 413)
    return "The file or folder is larger than the workspace limit";
  if (status === 429 || status >= 500)
    return "The workspace is busy; try again in a moment";
  return code.replace(/_/g, " ");
}

/** Turns anything a provider call throws into a provider error VS Code understands. */
export function toProviderError(error: unknown): Error {
  if (error instanceof FsHttpError)
    return FileSystemProviderError.create(
      messageFor(error.status, error.code),
      errorCodeFor(error.status, error.code),
    );
  if (error instanceof Error) return error;
  return FileSystemProviderError.create(
    "unknown error",
    FileSystemProviderErrorCode.Unknown,
  );
}
