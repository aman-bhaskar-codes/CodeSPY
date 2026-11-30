# VSC-2: file systems for the VS Code shell

Status: **partial**. The backend routes and the frontend providers are built and tested separately; the providers have not been exercised
inside the running workbench against a real backend.

## Backend (`/api/v1/agent-sessions/{id}/fs/*`)
`stat`, `dir` (1,000 entries per page, cursor by name), `file` (GET bytes with `ETag`, PUT bytes with optional `If-Match`), `mkdir`, `delete`,
`rename`, `copy`. Code: `contracts/agent_fs.py`, `services/agent/fs.py`, `api/agent_fs_routes.py`; capabilities declared (reads need the repository read
capability, writes the edit-files capability); inventory baseline updated and reviewed.

Behaviour worth knowing:
- Every write goes through the same `WorkspaceService.apply` as the agent and the existing save route: one revision (author `user`) with its
  `workspace.revision` event, and a replayed change is a no-op. No separate idempotency key is needed.
- A PUT whose `If-Match` is stale answers **412** with the other author; other conflicts answer 409. Existing-file, directory, parent-is-a-file,
  sensitive path (403), size (413, 8 MiB: the sandbox's own limit, not the plan's 10), and path-rule refusals (422) are covered.
- The sandbox stores files only. A directory exists while a file is below it; `mkdir` writes an empty `.gitkeep` that listings hide, and deleting a
  directory that holds only that placeholder is allowed without `recursive`.
- One sandbox call carries 200 changes. A directory rename, copy or delete over 200 files runs as several calls: each is atomic, the whole is not.
  Directory operations stop at 2,000 files (413). The plan said 10,000 per batch; that needs a different sandbox call. Overwrite is delete then move or
  write, because a path may appear once per call.
- `mtime` from the server is the newest revision time, not the file's. The provider does not use it (see below).
- No batch/upload route yet (the plan makes it optional for VSC-3).

Tests: `backend/tests/agent/journey/test_fs_routes.py` (9, PostgreSQL): every operation, paging, hostile and sensitive paths, create/overwrite/If-Match,
an agent edit making a user save conflict, replay as a no-op, size limits, rename/copy/delete trees, a 450-file rename in several calls, CSRF, and a
second user refused on every route.

## Frontend (`frontend/src/vscode/providers/`)
`fsApi.ts` (HTTP client), `fsErrors.ts` (HTTP to `FileSystemProviderError`, section 8.3), `workspaceFs.ts` (editable provider with copy and a revision
watcher), `snapshotFs.ts` + `snapshotTree.ts` (read-only provider over the inventory and the model-safe source view), `workspaceWatch.ts` (session
stream to changed paths), `labels.ts` (label formatters), `sessionLocation.ts` and `realFs.ts` (a session named by `?session=&repo=&snapshot=` opens the
real file systems; otherwise the fixture stays the default).

Decisions:
- **mtime**: VS Code reads a newer `mtime` as "changed on disk", so the provider gives each distinct content hash the time it was first seen. A file nobody
  changed keeps its `mtime` however many others change; a changed one gets a new one, which brings up VS Code's own conflict flow. `If-Match` on every
  save of a file the provider has read is the backstop; a lost save reads "The file was changed by the agent or another tab".
- The snapshot's whole inventory is read once (200 per page, at most 50,000 files, then a clear error) and kept as a tree.
- Watching classifies each changed path as added, updated or deleted by asking the server, for at most 200 paths per revision.

Tests: `fs.test.ts` (21, vitest): HTTP shapes, error mapping table, listing and hashes, conflict on save, create without a hash, mkdir/rename/copy/delete,
revision events to added/updated/deleted, the snapshot's read-only wording, sorted listing and omitted files, and the address parsing.
The existing 368 frontend tests, typecheck, lint and the workbench production build pass.

## Not done
- No browser check of the providers against a running backend; `vscode/explorer-files.spec.ts` was not written. Open for Editing, undo, native Upload and
  Download, drag and drop and Save As are untested with these providers.
- The CSRF token is read once when the workbench starts; a rotation mid-session would fail writes until reload.
- The watcher opens its own event stream; VSC-7 should share the agent's connection.
- Binary files and files over 8 MiB are not handled beyond refusing them; text files over 1 MiB were readable before by the older route and are now
  limited only by 8 MiB here.
