# VSC-3: Open Folder and Clone in the VS Code shell

Status: **partial**. Open Folder and Clone Git Repository work as commands, with the browser parts verified live and the server flow
verified against fakes. The full path through real admission was not run.

## Built (`frontend/src/vscode/open/`)
- `zip.ts`: a dependency-free zip writer (deflate through `CompressionStream`, UTF-8 names, regular files, mode 0644). Its output was read back by
  Python's `zipfile` and accepted by the real `inspect_zip_bytes` admission inspector (all files eligible).
- `folder.ts`: reads a folder from `showDirectoryPicker` (Chrome, Edge) or a folder input (others), skips `.git`, `node_modules`, virtualenvs, caches and OS
  files, skips single files over 8 MiB, and stops with a clear error beyond the admission limits (10,000 entries, 100 MiB).
- `openFolder.ts`: `openLocalFolder` (zip, create repository, reserve, upload, wait for admission, start a session) and `cloneRepository` (the existing
  public GitHub import, then the same wait and session). Cancel stops the upload, cancels the submission and starts no session; a rejected or failed
  folder, or a timeout, releases the reservation too. `workbenchUrl` builds the address that reloads onto the new session (and keeps `?chat=`).
- `commands.ts` and `realIntake.ts`: `codespy.openLocalFolder` and `codespy.cloneRepository` (listed in the palette under "CodeSPY"), taking over the built-in
  `workbench.action.files.openFolder`, `...openFolderViaWorkspace` and `git.clone` ids so VS Code's own menu items run them. The extension API cannot replace a
  built-in id, so they register on the workbench's own command registry. Progress is a cancellable notification.

## Open Codebase

File → Open Codebase and the CodeSPY command in the Command Palette open a keyboard-accessible source picker.
The picker describes folder copies and public GitHub snapshots before handing off to the existing import flows.

## Verified

On 2026-12-12, the workbench browser suite passed all 3 specs, including keyboard entry, source descriptions,
GitHub URL validation and Escape dismissal. The folder and ZIP suites passed all 14 tests. Frontend type checking
passed. This browser check used the workbench fixture without a running API.

- 12 unit tests (`open.test.ts`) and 3 zip tests; the whole frontend suite (382), typecheck and lint pass.
- In the running workbench against the local API, with a stubbed folder picker: File > Open Folder... called the picker, created a repository,
  reserved the upload, sent the zip, polled the submission, and showed "Opening Demo Project: Checking the files" with Cancel. Cancel sent
  `DELETE /submissions/{id}`, created no session and did not navigate.
- Clone Git Repository... shows its input; an invalid address shows the validation message and sends nothing.

## Not done
- **The full path was not run**: the local API (`agent_local.py`) has no admission worker, so a submission never reaches `admitted`; success, rejection and
  the new session were verified only with fakes. A real upload also needs the admission image.
- Clone was not run against a real import (no GitHub integration locally); private repositories and the GitHub App picker are not offered.
- The Welcome walkthrough, "Recent" from the server and the optional `/fs/batch` upload route are not built.
- The real folder picker was stubbed (it cannot be driven headless); the folder-input fallback is covered by a unit test only.
- Dropping files onto the Explorer and Upload... still write through the workspace provider (VSC-2), not this path.
