# Supply chain (Track P, step P4)

Status 2026-12-10. Local commit only; nothing pushed, so the workflow has not run on GitHub.

## Done
- **Actions pinned by commit SHA** in every workflow (checkout, setup-node, setup-python, setup-uv, upload-artifact, configure-aws-credentials), each with its tag in a comment. SHAs were resolved from the tags with `gh api` today; Dependabot's `github-actions` ecosystem (already configured, with the `uv` and both `npm` ones) will update them.
- **`.github/workflows/supply-chain.yml`:** weekly and on lockfile changes. Python: `uv export` of the locked runtime set, `pip-audit` (pinned 2.10.1, hashes required) and a CycloneDX SBOM (`cyclonedx-bom` 9.0.2). Node (frontend and the TypeScript analyzer): `npm audit --omit=dev` and `npm sbom`. Reports and SBOMs are uploaded as artifacts. The audits do not fail the run yet (`continue-on-error`), by design, until the findings below are triaged.
- **Duplicate files removed** (`git rm`): `backend/app/db/guard 2.py`, `backend/app/db/session 2.py`, `infra/searxng/settings 2.yml`. All three were tracked, byte-identical to their originals (checked with `diff`) and referenced by nothing.
- **`publication.py`:** the two f-string `SET LOCAL` statements now use `set_config(name, value, true)` with bound values (the values were already range-checked integers, so this was hardening, not a live injection). Security baseline updated; the publication path still passes on PostgreSQL 16 (binary facts and index publication tests).

## Findings the owner must decide
`npm audit --omit=dev` on `frontend` reports 84 vulnerabilities (1 low, 76 moderate, 4 high, 3 critical). Critical and high:
- `@hey-api/openapi-ts` (direct; critical) and its `@hey-api/shared` and `cross-spawn` (critical): the SDK generator. The suggested fix is a downgrade to 0.90.10. It is used at build time (`npm run codegen:api`), so it may be a dev tool listed as a runtime dependency.
- `react-router-dom` / `react-router` (high; prototype pollution, fix 7.18.7), `markdown-it` (high; fix 14.3.3), `dompurify` (high; reached through `@codingame/monaco-vscode-api`).
I did not upgrade anything: these are changes with behavior risk and need a decision (and a test pass) of their own.

## Not done
- The Python audit and SBOM steps were not run (the tools were not downloaded here); `uv export` of the set does work. The Node SBOM command was run only on `frontend`.
- No gating threshold yet, no license check, no container image scan, no gitleaks step in CI beyond what exists.
