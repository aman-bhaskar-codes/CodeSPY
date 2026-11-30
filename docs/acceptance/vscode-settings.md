# VSC-10: settings and keybindings follow the person

Status: **partial**. Settings and keybindings are stored per person on the server and applied at start; verified live for settings. The plan's
CodeSPY configuration keys (section 7) and migration of the old shell's overrides were not done.

## Backend
- Migration `0062_user_preferences`: one row per person and kind (`settings` or `keybindings`), the text exactly as saved, and a revision that only moves
  forward; keyed by the person (a person's settings follow them into every organisation). API role may read, insert and update; broker and operator read only.
- `GET` and `PUT /api/v1/me/settings` and `/api/v1/me/keybindings` (`api/preferences_routes.py`, `contracts/preferences.py`): the person comes from the session. A save
  names the revision it was based on; a different current revision is a **409 carrying the stored text**. A save is checked first: JSON with comments (comments and
  trailing commas allowed, text kept as written), at most 64 KiB, settings one object and keybindings a list of objects, at most 500 entries, depth 6, plain key names, string
  values under 4,096 characters, and **no key that looks like a secret** (secret, password, token, api key, credential, private key). Refused content is a 422 and nothing is stored.
- Tests (`tests/preferences`, 17): the comment stripper (not touching `//` inside strings), good and bad content, size, save/read/revisions/conflicts/a second first-save,
  refusal and CSRF, two people isolated, and an anonymous caller refused.

## Frontend (`frontend/src/vscode/preferences/`)
- At start the workbench loads both texts and starts from them. The server's copy wins once it has one; before that (revision 0) the file already in this
  browser is kept and saved to the server straight away, so settings made before this existed are not lost. If the server cannot be reached the browser starts as before and saves nothing.
- A change to either user file is saved after one second of quiet, on the revision it started from. A save that lost to another tab is retried once on the newer revision
  (last writer wins); a refused or failed save is dropped and the next change tries again.
- Tests: 6 unit tests (load, debounce, unchanged file, conflict retry, failure) and the whole frontend suite (396), typecheck and lint pass.

## Verified live
Seeded a setting on the server, loaded the workbench, and the editor used it (font size 22 px); opened User Settings (JSON), changed it, and the server held the new text
at revision 2. Typing had left a stray `"}` that made the file invalid JSON; the server refused it and kept the earlier valid copy until it was fixed.
Found and fixed on the way: the workbench's own start-up helper never overwrites an existing user file, so the server's text had no effect until `overwrite` was set.

## Not done
- The `codespy.*` configuration contributions and their server-side bounds by organisation policy; the migration of keybinding overrides kept by the old shell.
- Keybindings sync was not driven live (same code path as settings, unit-tested only).
- Merge on conflict is last-writer-wins, not a merge; another tab's change made in the same second can be overwritten.
- Settings are not encrypted at rest beyond the database's own protection; the secret-name check is a guard, not a guarantee.
