import * as vscode from "vscode";
import { CommandsRegistry } from "@codingame/monaco-vscode-api/vscode/vs/platform/commands/common/commands";
import type { IDisposable } from "@codingame/monaco-vscode-api/vscode/vs/base/common/lifecycle";
import { api } from "../../api/client";
import {
  FolderTooLargeError,
  fromFileList,
  walk,
  type FolderSelection,
} from "./folder";
import {
  cloneRepository,
  openLocalFolder,
  OpenFolderError,
  workbenchUrl,
  type OpenProgress,
  type Opened,
} from "./openFolder";
import { realIntakeApi } from "./realIntake";

const intake = () =>
  realIntakeApi(async () => (await api.session()).csrf_token);

/** Chrome and Edge give a directory handle; everywhere else a folder input is the way to choose one. */
async function pickFolder(): Promise<FolderSelection | null> {
  const w = window as unknown as {
    showDirectoryPicker?: (o?: object) => Promise<FileSystemDirectoryHandle>;
  };
  if (typeof w.showDirectoryPicker === "function") {
    try {
      return await walk(await w.showDirectoryPicker({ mode: "read" }));
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError")
        return null;
      throw error;
    }
  }
  return new Promise((resolve, reject) => {
    const input = document.createElement("input");
    input.type = "file";
    input.setAttribute("webkitdirectory", "");
    input.onchange = () => {
      try {
        resolve(input.files?.length ? fromFileList(input.files) : null);
      } catch (error) {
        reject(error);
      }
    };
    input.oncancel = () => resolve(null);
    input.click();
  });
}

/** Runs an import under a cancellable notification and opens the result; shared by Open Folder and Clone. */
async function runImport(
  title: string,
  run: (progress: OpenProgress) => Promise<Opened>,
): Promise<void> {
  let opened: Opened | null = null;
  await vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title,
      cancellable: true,
    },
    async (progress, token) => {
      const controller = new AbortController();
      token.onCancellationRequested(() => controller.abort());
      try {
        opened = await run({
          report: (message) => progress.report({ message }),
          signal: controller.signal,
        });
      } catch (error) {
        if (error instanceof OpenFolderError && error.code === "cancelled")
          return;
        void vscode.window.showErrorMessage(
          error instanceof OpenFolderError
            ? error.message
            : "That could not be opened",
        );
      }
    },
  );
  const result = opened as Opened | null;
  if (result)
    window.location.assign(workbenchUrl(result, window.location.href));
}

const GITHUB_URL =
  /^https:\/\/github\.com\/[A-Za-z0-9-]+\/[A-Za-z0-9_.-]+(\.git)?(\/tree\/[A-Za-z0-9_./-]+)?\/?$/;

/** `codespy.cloneRepository`: Clone Git Repository... for a public GitHub URL, through the existing import. */
export async function cloneRepositoryCommand(): Promise<void> {
  const url = await vscode.window.showInputBox({
    title: "Clone Git Repository",
    prompt: "Paste a public GitHub repository URL",
    placeHolder: "https://github.com/owner/repository",
    ignoreFocusOut: true,
    validateInput: (value) =>
      GITHUB_URL.test(value.trim())
        ? undefined
        : "Enter a https://github.com/owner/repository URL",
  });
  if (!url) return;
  const address = url.trim();
  await runImport(`Cloning ${address}`, (progress) =>
    cloneRepository(address, intake(), progress),
  );
}

/**
 * `codespy.openLocalFolder`: replaces File > Open Folder... (VS Code for the Web edits a local folder in place;
 * CodeSPY imports a copy because the agent and the terminal run in the cloud sandbox, plan decision O36).
 */
export async function openLocalFolderCommand(): Promise<void> {
  let selection: FolderSelection | null;
  try {
    selection = await pickFolder();
  } catch (error) {
    void vscode.window.showErrorMessage(
      error instanceof FolderTooLargeError
        ? error.message
        : "The folder could not be read",
    );
    return;
  }
  if (!selection) return;
  const chosen = selection;
  if (chosen.files.length === 0) {
    void vscode.window.showWarningMessage("That folder has no files to open.");
    return;
  }
  await runImport(`Opening ${chosen.name}`, (progress) =>
    openLocalFolder(chosen, intake(), progress),
  );
}

/** The built-in ids File > Open Folder runs: the web build uses the workspace form, desktop-style bindings the plain one. */
const OPEN_FOLDER_IDS = [
  "workbench.action.files.openFolder",
  "workbench.action.files.openFolderViaWorkspace",
];

/**
 * Registers CodeSPY's commands and takes over the built-in Open Folder and Clone ids, which keeps VS Code's own titles and
 * keybindings. The extension API cannot replace a built-in id, so this registers on the workbench's own command registry
 * (same thread); the latest registration of an id is the one that runs.
 */
export function registerOpenFolderCommands(): IDisposable[] {
  const registrations: [string, () => Promise<void>][] = [
    ["codespy.openLocalFolder", openLocalFolderCommand],
    ...OPEN_FOLDER_IDS.map((id): [string, () => Promise<void>] => [
      id,
      openLocalFolderCommand,
    ]),
    ["codespy.cloneRepository", cloneRepositoryCommand],
    ["git.clone", cloneRepositoryCommand],
  ];
  return registrations.map(([id, handler]) =>
    CommandsRegistry.registerCommand(id, () => handler()),
  );
}
