# Capability matrix (SEC-1)

Who may do what, in one place: `backend/app/security/capabilities.py`.

## The matrix

| Capability | viewer | member | admin | owner |
|---|---|---|---|---|
| `repo_read` | yes | yes | yes | yes |
| `repo_write`, `analysis_run`, `investigation_run`, `memory_review` | | yes | yes | yes |
| `agent_start`, `agent_command`, `agent_approve`, `agent_edit_files`, `agent_terminal` | | yes | yes | yes |
| `org_audit_read`, `org_kill_switch`, `org_usage_read`, `org_policy_write`, `org_members_write` | | | yes | yes |
| `org_delete` | | | | yes |

Roles only add up. `org_policy_write`, `org_members_write` and `org_delete` have no route yet: they are defined so
the first route that needs them has an answer. The matrix describes today's behaviour: a viewer cannot write,
administrators (owner or admin) use the organisation routes, a member does everything else, with the repository
grant, GitHub binding and session ownership checks still applying on top.

## Where it is enforced

- `require_repository` (`app/security/authorization.py`) now asks `can(role, REPO_WRITE)` instead of comparing to
  `"viewer"`, so every route that asks for write authority goes through the matrix.
- The administrators' routes (`agent_admin_routes.py`) and the usage route (`usage_routes.py`) ask for
  `ORG_AUDIT_READ`, `ORG_KILL_SWITCH` and `ORG_USAGE_READ`.
- `require(ctx, capability)` refuses like the routes already do (a 404) for anything new.

## Every route is declared

`ROUTE_CAPABILITIES` maps every `(method, path)` the application serves (121 entries, the terminal WebSocket
and the streams included) to a capability, to `Access.AUTHENTICATED` (any signed-in person) or to `Access.PUBLIC`
(health, API description, sign-in start and callback, the signed webhook, the session probe). A test walks the
served routes and fails on one that is not declared, and on a declaration for a route that no longer exists.

## Checks (`backend/tests/security/test_capabilities.py`, 89 tests)

1. Truth table: every role against every capability, and that roles only add up.
2. Route coverage: nothing undeclared, nothing stale, and the public list is exactly the known ten paths.
3. Consistency: a handler that asks for write authority must declare a writing capability, and a route declared
   read-only must not ask for it.
4. Behaviour: a viewer, member, admin and owner each call real routes (repository metadata, create a session, send
   a message, save a file, audit, kill switch, usage); every call returns 404 exactly when the matrix says no.

Run: `uv run --frozen --all-packages --all-groups pytest -c backend/pyproject.toml backend/tests/security/test_capabilities.py -q`
(with the disposable database for the route and behaviour tests). `backend/tests/security`, `agent` and `usage`: 678 passed, 88 skipped.

## Deviations and limits

- The spec said each route declares its capability with a decorator or `openapi_extra`. The declaration is one
  central table instead, so the whole matrix reads on one page and one test covers it; the effect (a new route
  cannot ship without a declaration) is the same. Handlers still call the existing context helpers with `write=`.
- The behaviour test covers one representative route per capability family, not all 121 routes; the consistency
  check and the existing per-route tests cover the rest. The terminal WebSocket is declared but not exercised by role.
- Capability is the role part only. Repository grants (`read` or `write`), GitHub binding and session ownership
  are separate checks that stay as they are.
