# DE-6: a person's persistent home (first slice)

Status: **partial** (2026-12-01). Code: `backend/app/adapters/sandbox/homes.py` (`HomeStore`), `devcontainer.py` (mount, quota check), `backend/app/api/home_routes.py`,
`SandboxSpecV1.principal_id`.

## What was built
- **A home per person per organisation**, kept on the host under `root/<org>/<principal>` and mounted as the container's home (`/home/sandbox`, replacing the bounded tmpfs)
  when the dev container is given a `HomeStore` and the session's owner (`WorkspaceService` now passes `principal_id` in the sandbox spec; the field is optional). Without a store or a
  principal the home is the old tmpfs that goes with the container. The path comes only from the two ids, so one person's home cannot be named for another.
- **Quota (default 5 GiB):** when the home is over it, the oldest cache files go first (pip, npm, cargo registry, go modules, maven, gradle caches, mise), never anything else; if the person's own files
  alone exceed the quota, nothing is deleted and commands are refused with `home_over_quota` until they free space or reset. The check runs when the container starts (never blocks opening) and at most
  every 30 s when a command starts. Symlinks are never followed, evicted through or archived.
- **Routes** (member with the terminal capability; others get 404): `GET /api/v1/orgs/{org}/me/home` (size, quota, over), `POST .../reset` (409 while a live dev container of that person uses the home),
  `GET .../download` (a zip of regular files only). These are the back end of the plan's account-page "Reset home" and "Download home"; no page was built.
- The container's tokens (CodeSPY and server connection token) live in its own tmpfs, never in the home.

## Verified
- 4 store tests (no Docker): oldest-cache-first eviction keeps the person's files; a home over quota with only their own files is reported over and nothing of theirs is deleted, reset empties it;
  homes are separate per person and organisation; symlinks are not followed, evicted through or archived.
- 3 real-Docker tests: a file written in the home is present in the person's next session (a new container) and absent for another person and for the same person in another organisation;
  without a principal nothing persists on the host; over-quota caches are evicted at start and a home that stays over refuses commands, keeps their files, and works again after reset.
- 1 route test at the current schema: status, download holds only the caller's files, reset refused while in use then works and leaves another person's home alone, a viewer gets 404.
  Security suite (112 tests, inventory baseline updated for the three routes and two new files) and the sandbox and remote suites pass; mypy and ruff clean.
  One unrelated test, `test_docker_terminal.py::test_the_window_size_reaches_the_shell_and_follows_a_resize` (per-command Docker sandbox), failed once in three runs: a timing flake in resize, not touched by this change.

## Not done
- No account-page UI (Reset home, Download home, usage bar); no OpenAPI/SDK entries for the routes were generated.
- A command that fills the home while it runs is not stopped (the workspace has a watch loop; the home is only checked before commands and at start); a runaway write can overshoot until the next check.
- Home size is measured by walking the folder (capped at 2,000,000 files); cost on a large home was not measured. Eviction is by file modification time, not access time.
- Hosted tier: no S3-synced archive on suspend and restore on start (P12 HB-5); local Docker only. The home is a host folder, not a Docker volume; mounting it on a machine where the API
  and Docker run on different hosts is not handled.
- Default home path inside the container is `/home/sandbox` (the existing HOME), not `/home/dev` as the plan says; shell dotfiles from the image's own `dev` home are not copied in.
