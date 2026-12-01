# VSC-5: Search and Quick Open on the session workspace

Status: **partial**. Text search and file search work for the editable workspace; the snapshot, symbols and replace were not done.

## Backend
- `GET /api/v1/agent-sessions/{id}/fs/search` (pattern, regex, case, whole word, include and exclude globs, limit up to 2,000): runs the agent's own
  `grep` inside the sandbox with a 10 s timeout, then filters by the globs (VS Code semantics: a pattern with no slash matches at any depth, a folder name matches
  everything under it), hides credential files, cuts each line at 400 characters and says when the result was truncated. A bad pattern answers 422, a slow
  one 504. The server returns matching lines; the client works out the highlight ranges, so no regular expression of the person's runs on the server
  outside the sandbox.
- `GET .../fs/files`: every file path (placeholders and credential files left out, at most 20,000) for Quick Open.
- Both are read routes (repository read capability), session-scoped; the inventory baseline was updated and reviewed.
- Tests (`test_fs_routes.py`, 13 in all now): a scripted grep through the real route (filtering, credential files, globs, truncation, the flags actually
  sent), bad patterns, timeout, an outsider refused, and the path listing.

## Frontend
- `workspaceSearch.ts`: a search result provider registered with the workbench's search service after start-up, for text and file queries on the workspace scheme;
  `searchMatch.ts`: match ranges inside a line, glob lists, and the loose file-name match (VS Code ranks the results itself).
- Verified in the running workbench: Search in Files for "lifetime" showed "5 results in 2 files" with the workspace folder labels; Quick Open with "tokpy"
  listed `tokens.py` and opened it.
- Tests: 8 more unit tests (390 in all), typecheck and lint pass.

## Other changes made to test it
- `local_runtime.py`: the local demo's stand-in sandbox now answers `grep` (it only knew the test runner), which also helps the demo agent's own grep tool.
- `vite.config.vscode.ts` (dev server only): `/__reset-session` clears the local sign-in cookies, because the local API starts a new database every run and
  the browser's old cookie is then refused with 401 and cannot be cleared by the page.

## Not done
- The read-only snapshot has no search; the plan's lexical search for snapshots is not wired, and replace-in-files was not tried.
- Symbols (Outline, Go to Symbol, Ctrl+T), Go to Definition, and the performance budgets on the large fixture.
- Search was verified against the demo's stand-in grep, not the Docker sandbox's real one; flag handling is the same as the agent tool's.
- Results are returned in one batch, not streamed; matches past the limit are cut.
