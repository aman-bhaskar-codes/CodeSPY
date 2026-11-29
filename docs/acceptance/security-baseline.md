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
