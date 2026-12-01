# VSC-9: Source Control for the session workspace

Status: **partial**. Source Control shows what the session changed against the snapshot it started from, and each change opens VS Code's own diff; the agent's problems appear in the Problems panel.
The Timeline shows the session's checkpoints per file with Restore; commit and publish are not built.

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

## Agent problems in the Problems panel (added)
- `diagnostics/problems.ts` and `agentDiagnostics.ts`: the session's own report (failing tests, contradicted claims, failed tools, errors, edit conflicts, from the same `agentProblems` the agent panel uses) as a
  diagnostic collection "CodeSPY agent": errors for failing tests, errors and conflicts, warnings for claims and tools; grouped by file with the line when the report names one, and problems that name no
  file (or a path the workspace could not hold) on the workspace root. It rebuilds only when the set of problems changes.
- **A defect found live and fixed**: `agentProblems` counted every test run, so a failure that a later passing run had fixed stayed in the list. Only the latest run of each runner counts now (this also
  corrects the classic shell's Problems tab, which shares the function); a test covers it, including that another runner does not clear pytest's failure.
- Driven live: with the agent's change applied only in part, the tests failed ("1 failed"); the Explorer marked `tests`, `backend` and the workspace with error dots, the status bar showed 1 error, and the Problems
  panel listed `test_auth.py` with "pytest: backend.tests.test_auth::test_token_lifetime — assert 3599 == 3600" from "CodeSPY agent(test)". After the rest of the change was applied and the tests passed, the entry stayed
  until the fix above; after the fix and a reload the status bar showed 0 errors. Tests: 3 for the grouping, and the problems test.
- The test report names no line, so entries show at line 1.

## Timeline "CodeSPY Checkpoints" (added)
- `timeline/items.ts`, `timelineProvider.ts`: the Timeline view for a workspace file lists each revision of the session that changed it, newest first, named by the agent's checkpoint ("After applying 3 hunk(s)") or by who
  made it ("Agent edit", "Your save"), with "revision N · restore point" and the time. A revision is a restore point when its checkpoint can be found, by the revision event's own id or by the checkpoint event that names
  that revision (the agent's checkpoint event follows the revision event, so the second case is the usual one: found while driving it live; a test covers it). Revisions gained a timestamp from the event.
- Choosing a restore point opens **Restore checkpoint** with three choices (Files, Conversation, Files and conversation, each with a plain description), then a modal confirmation, then the existing restore request.
- Driven live: after the agent applied its change, `tokens.py`'s Timeline showed "After applying 3 hunk(s) · revision 1 · restore point · 1 min"; choosing it, picking Files and confirming recorded `checkpoint.restored` (`cp1`, `files`) in the session's events.
- Not seen: a restore that actually changes the file (the checkpoint chosen was the current state), and the Conversation and Files-and-conversation choices; an entry that is not a restore point (clicking it does nothing).
- Tests: 5 for the entries and signature; the whole frontend suite, typecheck and lint pass.

## Not done
- Commit and Publish Branch.
- The editor gutter's quick-diff markers were not looked at live (the provider is registered, the diff editor was).
- Opening a deleted or added file's command, and reverting a change from Source Control, were not tried.
- The agent journey in the browser did not run in this check (the message did not send from my script), so the changes came from direct writes; the agent's own writes use the same route and event.
