# Acceptance: editing workspace files

Scope: the person editing a file in an agent session's workspace, saving it against the version they started from, and what
happens when the agent (or anyone else) changes the same file meanwhile. Related: [the agent panel](agent-panel.md),
[sessions, checkpoints, mode](agent-sessions.md), [the source editor](source-editor.md).

## What exists

| Part                                                                                   | Where                                                                     |
| -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Read and save routes, conflict event                                                   | `backend/app/services/agent/files.py`, `app/api/agent_routes.py`          |
| Files dialog (changed files, open by path), editor, save, conflict view, Ask to rebase | `frontend/src/features/agent/files/`                                      |
| Editable Monaco, loaded on first use, with a plain text box where Monaco cannot run    | `files/MonacoEditable.tsx`, `files/FileEditor.tsx`                        |
| Scripted server with the same routes and a hook to make the agent edit a file          | `features/agent/fake/workspaceFiles.ts`, `frontend/fixtureAgentPlugin.ts` |

## The routes

- `GET /api/v1/agent-sessions/{id}/files?path=` returns `{path, content, sha256, size, revision}` for a text file in the session's
  workspace. It refuses credential files (403), files over 1 MiB (413), non-text files (415), unsafe paths (422), unknown files (404);
  another person's session is 404.
- `PUT /api/v1/agent-sessions/{id}/files` with `{path, content, base_hash}` writes the file as a user revision only if the file still
  has `base_hash` (null creates a new file). Otherwise it answers 409 `workspace_conflict` with both hashes and who made the other
  change, and records exactly one `workspace.conflict` event (a repeat does not add another). Saving identical content changes
  nothing. A save is refused only while a restore holds the session, not while the agent works.

## Checks

- **Simultaneous edit gives one conflict and no lost text:** in a browser against the scripted server and against the real API and
  PostgreSQL, a stale save is refused, the file on the server is untouched, the three versions are shown (base, yours, the
  workspace's), and exactly one `workspace.conflict` event exists. "Keep mine" then saves over the version it just saw. On the real
  backend, five rounds of a concurrent agent edit and user save each have one winner and the final text is the winner's.
- **The agent changing an open file:** a buffer with no edits follows the agent silently and says so; a buffer with unsaved edits is
  left alone and offers Reload or Compare.
- **Resolving:** Keep mine, Take theirs, and Ask agent to rebase (a message that tells the agent to read the person's version and not
  overwrite it; closed while the agent works, with the reason).
- **Safety of the buffer:** leaving with unsaved changes asks first; opening a file changes nothing (Save stays disabled); saving an
  unchanged file does nothing and reports nothing.
- **Accessibility:** axe finds no violations in the editor, with the agent-changed notice, and in the three-way view. Ctrl or Cmd
  with S saves from the editor.
- 296 unit tests, 46 fixture browser tests and 4 connected browser tests pass; backend lint, types and the whole agent suite pass.

## Limits

- **The workspace is the session's sandbox copy, not the repository.** Saving does not change the repository; publishing is separate
  and not built yet.
- **Files are exact text:** nothing is redacted in the editor (a redacted save would corrupt the file), so credential files are
  refused instead.
- **The three-way view shows the three texts side by side,** not a line-by-line merge.
- **A restore does not rewind the scripted server's virtual files;** the real backend restores them.
