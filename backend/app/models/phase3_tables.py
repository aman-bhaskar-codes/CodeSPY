"""Additive structural metadata; historical migrations remain independent."""

import sqlalchemy as sa

from app.models.phase2_tables import ck, col, created, fk, jobs, md, orgid, pk, uq

analysis_specs = sa.Table(
    "analysis_specs",
    md,
    orgid(),
    col("id", "uuid"),
    col("repository_id", "uuid"),
    col("snapshot_id", "uuid"),
    col("principal_id", "uuid"),
    col("config_json", "json"),
    col("config_hash"),
    col("toolchain_hash"),
    created(),
    pk("org_id", "id"),
    uq("uq_spec_scope", "org_id", "repository_id", "snapshot_id", "id", "config_hash"),
    fk(
        "fk_spec_snapshot",
        ["org_id", "repository_id", "snapshot_id"],
        "source_snapshots",
        ["org_id", "repository_id", "id"],
    ),
    fk("fk_spec_member", ["org_id", "principal_id"], "memberships", ["org_id", "principal_id"]),
    ck(
        "ck_spec_config",
        "jsonb_typeof(config_json)='object' AND octet_length(config_json::text)<=98304",
    ),
    ck("ck_spec_hashes", "config_hash ~ '^[0-9a-f]{64}$' AND toolchain_hash ~ '^[0-9a-f]{64}$'"),
)
structural_reports = sa.Table(
    "structural_reports",
    md,
    orgid(),
    col("snapshot_id", "uuid"),
    col("run_id", "uuid"),
    col("spec_id", "uuid"),
    col("repository_id", "uuid"),
    col("config_hash"),
    col("report_json", "json"),
    col("report_sha256"),
    col("normalized_sha256"),
    created(),
    pk("org_id", "snapshot_id", "run_id"),
    fk(
        "fk_report_run",
        ["org_id", "snapshot_id", "run_id"],
        "analysis_runs",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_report_spec",
        ["org_id", "repository_id", "snapshot_id", "spec_id", "config_hash"],
        "analysis_specs",
        ["org_id", "repository_id", "snapshot_id", "id", "config_hash"],
    ),
    ck(
        "ck_report_json",
        "jsonb_typeof(report_json)='object' AND octet_length(report_json::text)<=4194304",
    ),
    ck(
        "ck_report_hashes",
        "config_hash ~ '^[0-9a-f]{64}$' AND report_sha256 ~ '^[0-9a-f]{64}$' "
        "AND normalized_sha256 ~ '^[0-9a-f]{64}$'",
    ),
)
for table, tail in [(analysis_specs, "id"), (structural_reports, "run_id")]:
    sa.Index(
        "ix_" + table.name + "_history",
        *[table.c[n] for n in ["org_id", "repository_id", "snapshot_id", "created_at", tail]],
    )
structural_metadata = sa.MetaData()
structural_jobs = sa.Table(
    "jobs",
    structural_metadata,
    *[
        sa.Column(
            c.name,
            c.type,
            nullable=c.nullable,
            primary_key=c.primary_key,
            default=c.default,
            server_default=c.server_default,
        )
        for c in jobs.columns
    ],
    col("analysis_spec_id", "uuid", True),
)


ast_file_facts = sa.Table(
    "ast_file_facts",
    md,
    orgid(),
    col("snapshot_id", "uuid"),
    col("run_id", "uuid"),
    col("file_id", "uuid"),
    col("repository_id", "uuid"),
    col("spec_id", "uuid"),
    col("config_hash"),
    col("language"),
    col("status"),
    col("facts_json", "json"),
    col("facts_sha256"),
    col("symbol_count", "int"),
    col("import_count", "int"),
    col("export_count", "int"),
    created(),
    pk("org_id", "snapshot_id", "run_id", "file_id"),
    fk(
        "fk_ast_facts_run",
        ["org_id", "snapshot_id", "run_id"],
        "analysis_runs",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_ast_facts_file",
        ["org_id", "snapshot_id", "file_id"],
        "source_files",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_ast_facts_spec",
        ["org_id", "repository_id", "snapshot_id", "spec_id", "config_hash"],
        "analysis_specs",
        ["org_id", "repository_id", "snapshot_id", "id", "config_hash"],
    ),
    ck(
        "ck_ast_facts_json",
        "jsonb_typeof(facts_json)='object' AND octet_length(facts_json::text)<=1048576",
    ),
    ck("ck_ast_facts_status", "status IN ('parsed','partial')"),
)


binary_file_facts = sa.Table(
    "binary_file_facts",
    md,
    orgid(),
    col("snapshot_id", "uuid"),
    col("run_id", "uuid"),
    col("file_id", "uuid"),
    col("repository_id", "uuid"),
    col("spec_id", "uuid"),
    col("config_hash"),
    col("format"),
    col("architecture"),
    col("status"),
    col("facts_json", "json"),
    col("facts_sha256"),
    col("section_count", "int"),
    col("symbol_count", "int"),
    col("import_count", "int"),
    col("export_count", "int"),
    col("string_count", "int"),
    created(),
    pk("org_id", "snapshot_id", "run_id", "file_id"),
    fk(
        "fk_binary_facts_run",
        ["org_id", "snapshot_id", "run_id"],
        "analysis_runs",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_binary_facts_file",
        ["org_id", "snapshot_id", "file_id"],
        "source_files",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_binary_facts_spec",
        ["org_id", "repository_id", "snapshot_id", "spec_id", "config_hash"],
        "analysis_specs",
        ["org_id", "repository_id", "snapshot_id", "id", "config_hash"],
    ),
    ck(
        "ck_binary_facts_json",
        "jsonb_typeof(facts_json)='object' AND octet_length(facts_json::text)<=16777216",
    ),
    ck("ck_binary_facts_status", "status IN ('parsed','partial')"),
    ck("ck_binary_facts_format", "format IN ('elf','pe','macho')"),
)


bundle_file_facts = sa.Table(
    "bundle_file_facts",
    md,
    orgid(),
    col("snapshot_id", "uuid"),
    col("run_id", "uuid"),
    col("file_id", "uuid"),
    col("repository_id", "uuid"),
    col("spec_id", "uuid"),
    col("config_hash"),
    col("bundler"),
    col("source_map_kind"),
    col("minified", "bool"),
    col("truncated", "bool"),
    col("facts_json", "json"),
    col("facts_sha256"),
    col("source_count", "int"),
    col("host_count", "int"),
    col("capability_count", "int"),
    created(),
    pk("org_id", "snapshot_id", "run_id", "file_id"),
    fk(
        "fk_bundle_facts_run",
        ["org_id", "snapshot_id", "run_id"],
        "analysis_runs",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_bundle_facts_file",
        ["org_id", "snapshot_id", "file_id"],
        "source_files",
        ["org_id", "snapshot_id", "id"],
    ),
    fk(
        "fk_bundle_facts_spec",
        ["org_id", "repository_id", "snapshot_id", "spec_id", "config_hash"],
        "analysis_specs",
        ["org_id", "repository_id", "snapshot_id", "id", "config_hash"],
    ),
    ck(
        "ck_bundle_facts_json",
        "jsonb_typeof(facts_json)='object' AND octet_length(facts_json::text)<=16777216",
    ),
    ck(
        "ck_bundle_facts_bundler",
        "bundler IN ('webpack','vite','parcel','browserify','esbuild','rollup','unknown')",
    ),
    ck("ck_bundle_facts_map", "source_map_kind IN ('none','external','inline')"),
)


precise_edges = sa.Table(
    "precise_edges",
    md,
    orgid(),
    col("id", "uuid", default="gen_random_uuid()"),
    col("repository_id", "uuid"),
    col("snapshot_id", "uuid"),
    col("tool"),
    col("tool_version"),
    col("index_sha256"),
    col("edge_count", "int"),
    col("edges_json", "json"),
    created(),
    pk("org_id", "id"),
    uq("uq_precise_index", "org_id", "snapshot_id", "tool", "index_sha256"),
)
