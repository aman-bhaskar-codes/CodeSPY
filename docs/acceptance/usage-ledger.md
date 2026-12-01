# Usage ledger (BIZ-0)

An append-only record of what the product consumed, per organisation, so quotas, plans and cost analysis have
a history. Migration `0059_usage_events`; writer `app/services/usage.py`; reads `app/api/usage_routes.py`.

## What it guarantees

| Guarantee | Where it is enforced |
|---|---|
| One row per meter of each metered thing, once: `unique (org_id, source, source_id, meter)` and `INSERT ... ON CONFLICT DO NOTHING` | `UsageRecorder`, the table constraint |
| A row is written in the same transaction as the work it describes (it commits or rolls back with it) | every hook takes the caller's session |
| Rows cannot be changed or removed: the API and worker roles hold `INSERT` and `SELECT` only, and a trigger refuses `UPDATE` and `DELETE` for everyone | migration `0059`, `codespy_reject_mutation` |
| A model call's cost is carried once (on its first token row), so a sum of cost is the cost of calls | `record_model` |
| Tenancy: every read is filtered by organisation; administrators read their organisation, a person reads their own rows across organisations they belong to; others get 404 | `usage_routes.py` |
| Ranges are at most 92 days | `usage_routes.py` |

## Meters written today

| Source | Meter(s) | When |
|---|---|---|
| `agent_model` | `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens` | with ACC-1 `LimitService.settle` |
| `agent_sandbox` | `vcpu_seconds`, `gb_seconds` | after each command or test run the agent makes (the spec's default 2 vCPU and 4 GB, at least one second) |
| `agent_terminal` | `seconds` | when a person's terminal closes |
| `investigation_model` | as `agent_model` (thinking tokens counted as output) | `AccountingRepository.settle_generation` |
| `embedding` | `input_tokens` | `ProviderBudgetService.settle` on success |
| `analysis_job` | `admit_source`, `inventory_snapshot` (1 job each) | `job_finalization` |

## Reads

`GET /api/v1/orgs/{org_id}/usage?start=&end=&group_by=day|meter|principal|session` (owners and admins) and
`GET /api/v1/me/usage` (the caller). Each group is one key and meter with the summed quantity, cost and event count.

## Checks (`backend/tests/usage/test_usage_ledger.py`)

Model call: one row per non-zero token meter, cost carried once, replay writes nothing. Sandbox command: one pair of
rows per tool call. Recorder idempotent and skips empty meters. Admission writes one job row. `UPDATE` and `DELETE`
refused. Two organisations never see each other's rows. Grouped summary, range limit and 404 for members.

## Limits (not done)

- Other job kinds (structural analysis, scan, index, embed, investigation jobs) finish in database functions and are
  not metered yet; only admission and inventory finalization are.
- Terminal and sandbox time are measured in whole seconds by the service, not by the sandbox's own accounting; a
  hosted sandbox's lifetime meter waits for the hosted tier.
- The nightly comparison of `agent_daily_spend` with the ledger is not built.
- A subagent's model cost (reported through a read tool) is not yet written as a ledger row.
- Code that runs against a schema older than `0059` fails when it finalizes a job: the migration must run first.
