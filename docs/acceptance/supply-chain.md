# Supply chain (Track P, step P4)

Status 2026-12-10. Local commit only; nothing pushed, so the workflow has not run on GitHub.

## Done
- **Actions pinned by commit SHA** in every workflow (checkout, setup-node, setup-python, setup-uv, upload-artifact, configure-aws-credentials), each with its tag in a comment. SHAs were resolved from the tags with `gh api` today; Dependabot's `github-actions` ecosystem (already configured, with the `uv` and both `npm` ones) will update them.
- **`.github/workflows/supply-chain.yml`:** weekly and on lockfile changes. Python: `uv export` of the locked runtime set, `pip-audit` (pinned 2.10.1, hashes required) and a CycloneDX SBOM (`cyclonedx-bom` 9.0.2). Node (frontend and the TypeScript analyzer): `npm audit --omit=dev` and `npm sbom`. Reports and SBOMs are uploaded as artifacts. The audits do not fail the run yet (`continue-on-error`), by design, until the findings below are triaged.
- **Duplicate files removed** (`git rm`): `backend/app/db/guard 2.py`, `backend/app/db/session 2.py`, `infra/searxng/settings 2.yml`. All three were tracked, byte-identical to their originals (checked with `diff`) and referenced by nothing.
- **`publication.py`:** the two f-string `SET LOCAL` statements now use `set_config(name, value, true)` with bound values (the values were already range-checked integers, so this was hardening, not a live injection). Security baseline updated; the publication path still passes on PostgreSQL 16 (binary facts and index publication tests).

## Findings and what was done (2026-12-10)
`npm audit --omit=dev` on `frontend` first reported 84 vulnerabilities (1 low, 76 moderate, 4 high, 3 critical). Upgraded, pinned exactly: `react-router-dom` 7.18.4 to 7.18.7, `markdown-it` 14.1.0 to 14.3.3 (stays on major 14), `dompurify` 3.4.17 to 3.5.1. `@hey-api/client-fetch` moved to devDependencies: nothing imports it at run time (the generated SDK has its own `client`), it is only named in the `codegen:api` command, and its peer on the code generator was what put the generator's critical findings into the production audit. The generator (`@hey-api/openapi-ts` 0.99.0) is unchanged and still dev-only; regenerating the SDK produced no diff.
Result: production audit now shows 5 low findings, 0 moderate, high or critical. Typecheck, eslint, the production build and all 455 frontend tests pass. A full `npm audit` (including dev tools) still lists the generator's critical findings, which affect only the machine that runs codegen.

## Not done
- (Superseded by the run recorded at the end of this file.) The Python audit and SBOM steps had not been run. The Node SBOM command was run only on `frontend`.
- No gating threshold yet, no license check, no container image scan, no gitleaks step in CI beyond what exists.

## Python audit and SBOM, run locally
The CI commands were run on the locked runtime set (151 packages, hashes required): `pip-audit` 2.10.1 first found four known vulnerabilities, all in transitive packages the application does not import directly: dnspython 2.9.0 (via email-validator), lxml-html-clean 0.4.5 (via lxml), opentelemetry-api 1.45.1 (and the SDK and instrumentation packages that move with it), soupsieve 3.0.3 (via beautifulsoup4). `uv lock` upgraded exactly those to dnspython 2.9.2, lxml-html-clean 0.4.7, opentelemetry 1.45.2 / 0.66b2 and soupsieve 4.0 (a major release; nothing in `backend/app` imports bs4 or soupsieve). After that `pip-audit` reports no known vulnerabilities, and a CycloneDX SBOM of 154 components was generated. The unit, phase 4 unit, investigation unit (651) and agent tests (511 passed before the one database-only error) still pass. **Not done:** the built container images still carry the previous lock until they are rebuilt; the audit only knows published advisories (it is not proof of safety); the Node audits were not rerun; the CI steps still do not fail the run.
