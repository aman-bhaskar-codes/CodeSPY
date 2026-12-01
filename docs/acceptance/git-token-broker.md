# GH-2: Git credential helper and token broker (first slice)

Status: **partial** (2026-12-01). Code: `adapters/sandbox/git_credential_helper.py` (helper and in-container relay), `adapters/sandbox/git_credentials.py` (the host's end), `services/git_tokens.py` (broker policy),
`adapters/github/app_tokens.py` (GitHub App token minter), wiring in `DevContainerSandbox(git_credentials=...)`.
**Nothing here has talked to GitHub:** the owner has not created or given the code a GitHub App id and private key; the minter is tested against a stand-in server only.

## How a token reaches git
1. In a dev container with the feature, git is configured through environment variables (no image change): one credential helper, `!python3 /opt/codespy/git_credential_helper.py`, `credential.useHttpPath=true`, prompts off. The helper file is mounted read-only.
2. When git needs a password for `https://github.com/<owner>/<repo>`, the helper (standard library only) forwards `{host, path}` to a relay process in the container (a Unix socket in the container's tmpfs). `store` and `erase` do nothing, so git never keeps a token.
   Only `https` requests for `github.com` are forwarded; anything else gets no answer and git moves on.
3. The relay passes the request as one JSON line to the host over `docker exec -i` stdio. The host's `CredentialRelay` asks the session's broker and writes the answer back the same way. The token travels only through these pipes and process memory.
4. **The broker** (one per session) answers only for the repository the session is bound to (host and `owner/repo` path, ignoring case, a leading slash and `.git`), only while no organisation kill switch is engaged, and at most 60 times an hour. Every answer is an audit entry
   (`git.token_issued` with repository, write flag and expiry; `git.token_refused` with a reason); the token is in none. The helper sees only `refused`/`unavailable`/`rate_limited`, never why another repository was refused.
5. **The minter** signs a GitHub App JWT (RS256, valid under 10 minutes, backdated 30 s) with the App's private key and asks GitHub for an installation token limited to the one repository with `contents` and `metadata` permissions. A write token GitHub refuses (422)
   falls back to read-only. Failures become stable codes; none of GitHub's reply is kept. Traffic uses the pinned transport that reaches `api.github.com` only. The key is an explicit setting, held as a secret, never logged.

## Verified
- 8 tests with no Docker or network: the broker's repository, host and operation rules (11 refusals never reach the minter), audit entries without the token, kill switch, the hourly limit and its window, a failing minter costs a try and gives no detail; the minter's JWT (RS256 signature checked with the public key, `iss`, validity), the request body (one repository id, least permissions),
  the write-to-read fallback, every error code, and refusing a missing key, a non-RSA key or an unflagged transport; the helper's protocol (output format, only https GitHub, `store`/`erase` no-ops, a refusal or a missing relay gives git nothing).
- 2 real-container tests (universal dev image): `git credential fill` in the container returns the token for the bound repository; another repository gets nothing and never reaches GitHub; the token is found **nowhere** in the container afterwards (files under `/workspace`, `/tmp`, `/home`, `/opt`, every process's environment and command line);
  the rate limit holds through the real path; a broker that throws gives git a refusal, not a token; a session with no bound repository gets no helper answer; the relay stops with the session. The process allowlist and security baseline record the new `docker exec`. Security, sandbox and gateway suites pass.

## Not done (differs from the plan's GH-2)
- **No live check, and no wiring to a real App:** no setting reads the App id and key; nothing looks up the bound repository and installation for a session (the lookup against `github_repository_bindings`), so no session has a broker yet; no user-to-server token path for the person's own pushes (only installation tokens).
- **Fetch versus push is not known** to a credential helper, so a write-capable token is always asked for first. The plan's "push needs `contents: write`, refused without it" is enforced only by GitHub's reply; and "installation token for agent actions after approval" is not built (the person and the agent share one path).
- **Any process in the container can ask the helper**, so the agent's approved shell commands and user code can obtain the token for this one repository while it is valid (up to an hour); the plan's "the agent never sees a token" is therefore **not** guaranteed here, only limited by the per-command approval of the agent's commands and the hourly limit.
- The rate limit is in memory in one process; the kill-switch hook is an injected function, not yet connected to the organisation's switch; nothing yet prevents a token being issued once the session ended except that the relay stops with it.
- Other hosts (GitLab, Bitbucket) and a person-supplied token per host are not built; the container needs the network modes (registries) to use the token against GitHub, which was not tried here.
- The helper is mounted from the backend package, not installed in the dev image (`git-credential-codespy` as the plan names it).
