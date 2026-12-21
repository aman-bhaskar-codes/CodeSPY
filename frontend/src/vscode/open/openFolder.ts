import { buildZip } from "./zip";
import { toZipInputs, type FolderSelection } from "./folder";

/** What the upload needs from the server. Each is one existing route (plan section 10, VSC-3). */
export interface IntakeApi {
  createRepository(name: string, key: string): Promise<{ id: string }>;
  reserveUpload(
    repositoryId: string,
    filename: string,
    size: number,
  ): Promise<{ id: string }>;
  putContent(
    submissionId: string,
    zip: Blob,
    signal: AbortSignal,
  ): Promise<void>;
  submission(submissionId: string): Promise<{
    state: string;
    snapshot_id: string | null;
    error_code: string | null;
  }>;
  cancelSubmission(submissionId: string): Promise<void>;
  createSession(
    repositoryId: string,
    snapshotId: string,
  ): Promise<{ id: string }>;
}

export interface OpenProgress {
  report(message: string): void;
  /** Aborted when the person presses Cancel. */
  signal: AbortSignal;
}

export interface Opened {
  repositoryId: string;
  snapshotId: string;
  sessionId: string;
}

export class OpenFolderError extends Error {
  constructor(
    readonly code: "rejected" | "failed" | "timeout" | "cancelled",
    message: string,
  ) {
    super(message);
  }
}

const TERMINAL_BAD = new Set(["rejected", "failed", "expired", "cancelled"]);

function repositoryKey(name: string): string {
  const slug =
    name
      .toLowerCase()
      .replace(/[^a-z0-9._-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60) || "folder";
  return `${slug}-${crypto.randomUUID().slice(0, 8)}`;
}

/**
 * Open a local folder: zip it in the browser, upload through the existing upload and admission, then start a
 * session on the snapshot. Cancel stops the upload, cancels the submission and leaves no session behind.
 */
export async function openLocalFolder(
  selection: FolderSelection,
  api: IntakeApi,
  progress: OpenProgress,
  options: {
    pollMs?: number;
    timeoutMs?: number;
    sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<Opened> {
  const pollMs = options.pollMs ?? 1000;
  const timeoutMs = options.timeoutMs ?? 5 * 60_000;
  const sleep =
    options.sleep ??
    ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const cancelled = () => {
    if (progress.signal.aborted)
      throw new OpenFolderError("cancelled", "Cancelled");
  };

  progress.report(`Packing ${selection.files.length} files`);
  const zip = await buildZip(await toZipInputs(selection));
  cancelled();

  progress.report("Creating the repository");
  const repository = await api.createRepository(
    selection.name,
    repositoryKey(selection.name),
  );
  cancelled();
  const reserved = await api.reserveUpload(
    repository.id,
    `${selection.name}.zip`,
    zip.size,
  );
  try {
    progress.report("Uploading");
    await api.putContent(reserved.id, zip, progress.signal);
    cancelled();
    return await admitAndStart(api, repository.id, reserved.id, progress, {
      pollMs,
      timeoutMs,
      sleep,
    });
  } catch (error) {
    // Anything but success releases the reservation so nothing half-made stays behind.
    await api.cancelSubmission(reserved.id).catch(() => undefined);
    if (progress.signal.aborted && !(error instanceof OpenFolderError))
      throw new OpenFolderError("cancelled", "Cancelled");
    throw error;
  }
}

/** Create a blank workspace through the same admission flow as an imported folder. */
export function createBlankProject(
  name: string,
  api: IntakeApi,
  progress: OpenProgress,
  options?: Parameters<typeof openLocalFolder>[3],
): Promise<Opened> {
  const readme = new TextEncoder().encode("# New project\n");
  return openLocalFolder(
    {
      name,
      files: [
        {
          path: "README.md",
          size: readme.byteLength,
          read: async () => readme,
        },
      ],
      skipped: [],
    },
    api,
    progress,
    options,
  );
}

/** Waits for a submission to be admitted, then starts a session on its snapshot. Shared by upload and clone. */
export async function admitAndStart(
  api: Pick<IntakeApi, "submission" | "createSession">,
  repositoryId: string,
  submissionId: string,
  progress: OpenProgress,
  options: {
    pollMs: number;
    timeoutMs: number;
    sleep: (ms: number) => Promise<void>;
  },
): Promise<Opened> {
  progress.report("Checking the files");
  const deadline = Date.now() + options.timeoutMs;
  for (;;) {
    if (progress.signal.aborted)
      throw new OpenFolderError("cancelled", "Cancelled");
    const record = await api.submission(submissionId);
    if (record.state === "admitted" && record.snapshot_id) {
      progress.report("Starting the workspace");
      const session = await api.createSession(repositoryId, record.snapshot_id);
      return {
        repositoryId,
        snapshotId: record.snapshot_id,
        sessionId: session.id,
      };
    }
    if (TERMINAL_BAD.has(record.state))
      throw new OpenFolderError(
        record.state === "rejected" ? "rejected" : "failed",
        record.state === "rejected"
          ? `The folder was not accepted${record.error_code ? ` (${record.error_code.replace(/_/g, " ")})` : ""}`
          : "The upload failed",
      );
    if (Date.now() > deadline)
      throw new OpenFolderError("timeout", "The check took too long");
    await options.sleep(options.pollMs);
  }
}

/** Clone a public GitHub repository: the existing import, then the same admission and session as an upload. */
export async function cloneRepository(
  url: string,
  api: IntakeApi & {
    importGitHub(url: string): Promise<{ id: string; repository_id: string }>;
  },
  progress: OpenProgress,
  options: {
    pollMs?: number;
    timeoutMs?: number;
    sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<Opened> {
  const sleep =
    options.sleep ??
    ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  progress.report("Fetching the repository");
  const record = await api.importGitHub(url);
  try {
    return await admitAndStart(api, record.repository_id, record.id, progress, {
      pollMs: options.pollMs ?? 1000,
      timeoutMs: options.timeoutMs ?? 5 * 60_000,
      sleep,
    });
  } catch (error) {
    await api.cancelSubmission(record.id).catch(() => undefined);
    throw error;
  }
}

/** The workbench's address for a session, which reloads it onto that session's file systems. */
export function workbenchUrl(
  opened: Opened,
  base: string = window.location.href,
): string {
  const url = new URL(base);
  const chat = url.searchParams.get("chat"); // the opt-in chat stack stays as chosen
  url.search = new URLSearchParams({
    session: opened.sessionId,
    repo: opened.repositoryId,
    snapshot: opened.snapshotId,
    ...(chat ? { chat } : {}),
  }).toString();
  return url.toString();
}
