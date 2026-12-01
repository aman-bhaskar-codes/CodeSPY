# Security baseline (SEC-0)

Review: [security review](../engineering/security-review.md). Evidence:

- `scripts/security_inventory.py --check` passes against `backend/tests/security/inventory_baseline.json`: 121 routes,
  78 fixed and 6 reviewed non-fixed SQL statements, 14 process sites, 8 model-call sites, 36 file-access modules.
  A new one of any kind, or a non-fixed SQL statement with no written verdict, fails
  `backend/tests/security/test_inventory_and_hardening.py`.
- Hardening made in the review and tested: a hosted API serves no `/docs`, `/redoc` or `/openapi.json`; the
  publication timeouts are converted with `int()`.
- No open critical or high finding. Medium and low findings S-3 to S-12 are listed in the review as work items.
- `backend/tests/security`, `investigations` and `phase3`: 826 passed, 3 skipped (owned Linux image).

## Medium findings fixed afterwards

- S-3 per-process HTTP rate limits, S-4 audit entries for sensitive actions, S-5 security headers, S-6 Gemini refused in a
  hosted deployment, S-9 a scan of every statement on a tenant table (see the review for the detail and what is left).
- Checks: `backend/tests/security/test_api_hardening.py` (headers on every response and on refusals, HSTS only over HTTPS,
  route classes, bucket refill, per-caller and per-class buckets, eviction, a 429 with `Retry-After`, the switch for tests,
  the hosted Gemini refusal, an audit entry for a created repository and none for a failed or read request, a verifiable
  chain) and `test_tenant_filter.py` with `tenant_reviews.toml`.
- A regression from the knowledge graph indexes was found and fixed on the way: the metadata expression indexes broke the
  SQLite-based unit tests (91 errors); they are now written so both dialects accept them.

## Low findings closed afterwards

- S-10 the CSRF cookie is `HttpOnly`; S-12 log lines never carry an exception's message (`app/logging_safe.py`, enforced by a
  source scan in `test_log_content.py`, and an internal error reply to the model no longer quotes the exception); S-8 verified safe
  against double submission (`test_double_submit.py`); S-7 and S-11 accepted with written reasons. No finding is open except S-9's
  remaining limit (a pattern check, not row-level security) and the per-process scope of the rate limits.
