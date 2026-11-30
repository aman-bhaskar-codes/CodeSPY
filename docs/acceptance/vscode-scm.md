# VSC-9: Source Control for the session workspace

Status: **partial**. Source Control shows what the session changed against the snapshot it started from, and each change opens VS Code's own diff. Problems from the agent,
the Timeline of checkpoints, commit and publish are not built.

## Backend
- `GET /api/v1/agent-sessions/{id}/fs/changes`: files added (`A`), modified (`M`) or deleted (`D`) against the snapshot the session started from, using the same base-files port the
  agent's git tools use (credential files and empty-folder placeholders are left out). `404 no_base_snapshot` when the deployment has no base.
- `GET .../fs/base?path=`: a file as it was in that snapshot (404 if it did not exist then, 422 for bad paths), with an `ETag`. Read routes, session-scoped; inventory baseline updated.
- The local demo runtime now supplies base files over its demo snapshot (it had none).
- Test: `test_changes_and_base_files_against_the_starting_snapshot` (an edit, a new file, a delete, a folder placeholder and a credential file; base reads, deleted-file reads, bad path).

## Frontend
- `providers/baseFs.ts`: a read-only file system at `codespy-base:` URIs backed by `fs/base`, the left side of a diff and what quick diff compares against.
- `scm/sourceControl.ts`, `scm/changes.ts`: a "CodeSPY" source control with a **Changes** group (modified first, then added, then deleted struck through), a count badge on the activity bar icon, a diff command per
  modified file (open the original for deleted, the file for added), and `quickDiffProvider` for the editor gutter. It refreshes 400 ms after each `workspace.revision` event.
  The commit box is hidden: committing and publishing wait for the backend.
- `providers/revisionHub.ts`: one revision stream shared by the file system watcher and Source Control (it opened a second stream per listener before).
- Tests: 4 new unit tests (rows and ordering, refresh timing, the hub); the whole suite (402), typecheck and lint pass.

## Driven live
On the local API, after another writer edited `tokens.py`, added `notes/todo.md` and deleted `pyproject.toml` through the fs routes, Source Control listed "Changes 3" (the deleted file struck through) with a badge on its icon, updated without a reload.
Opening `tokens.py` showed VS Code's diff editor with the original `ttl = base - 1` on the left and `ttl = base` on the right and the native revert arrow.

## Not done
- Problems from the agent (failing tests, contradicted claims) as diagnostics; the Timeline "CodeSPY Checkpoints" provider with Restore; commit and Publish Branch.
- The editor gutter's quick-diff markers were not looked at live (the provider is registered, the diff editor was).
- Opening a deleted or added file's command, and reverting a change from Source Control, were not tried.
- The agent journey in the browser did not run in this check (the message did not send from my script), so the changes came from direct writes; the agent's own writes use the same route and event.
