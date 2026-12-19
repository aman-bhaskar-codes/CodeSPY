"""SQLAlchemy Core tables for agent sessions and their append-only event log (AEP/1)."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.models.phase2_tables import ck, col, created, fk, md, orgid, pk, uq

_JSON = JSONB().with_variant(sa.JSON(), "sqlite")

agent_sessions = sa.Table(
    "agent_sessions",
    md,
    orgid(),
    col("id", "uuid"),
    col("repository_id", "uuid"),
    col("base_snapshot_id", "uuid"),
    col("principal_id", "uuid"),
    col("mode"),
    col("status", default="'idle'"),
    col("model_profile"),
    sa.Column("limits_json", _JSON, nullable=False),
    col("last_seq", "bigint", default="0"),
    col("idempotency_key", nullable=True),
    col("request_digest", nullable=True),
    col("lease_owner", nullable=True),
    col("lease_until", "time", nullable=True),
    col("control", nullable=True),
    created(),
    col("updated_at", "time", default="clock_timestamp()"),
    pk("org_id", "id"),
    uq("uq_agent_session_idempotency", "org_id", "principal_id", "idempotency_key"),
    ck("ck_agent_session_mode", "mode IN ('plan','act')"),
    ck(
        "ck_agent_session_status",
        "status IN ('idle','running','waiting_approval','interrupted',"
        "'completed','failed','cancelled')",
    ),
    ck("ck_agent_session_profile", "model_profile IN ('agent','fast','deep')"),
)

agent_events = sa.Table(
    "agent_events",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("seq", "bigint"),
    col("type"),
    col("turn", "int", default="0"),
    col("parent", nullable=True),
    col("event_key", nullable=True),
    col("payload_ciphertext", "bytes"),
    col("payload_bytes", "int"),
    created(),
    pk("org_id", "session_id", "seq"),
    fk("fk_agent_event_session", ("org_id", "session_id"), "agent_sessions", ("org_id", "id")),
    uq("uq_agent_event_key", "org_id", "session_id", "event_key"),
)

agent_wakeups = sa.Table(
    "agent_wakeups",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("event_seq", "bigint"),
    created(),
    col("handled_at", "time", nullable=True),
    pk("org_id", "session_id", "event_seq"),
    sa.ForeignKeyConstraint(
        ("org_id", "session_id", "event_seq"),
        ("agent_events.org_id", "agent_events.session_id", "agent_events.seq"),
        name="fk_agent_wakeup_event",
        ondelete="CASCADE",
    ),
)

sa.Index(
    "ix_agent_wakeups_pending",
    agent_wakeups.c.created_at,
    agent_wakeups.c.org_id,
    agent_wakeups.c.session_id,
    agent_wakeups.c.event_seq,
    postgresql_where=agent_wakeups.c.handled_at.is_(None),
)

agent_session_checkpoints = sa.Table(
    "agent_session_checkpoints",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("sequence", "int"),
    col("state_digest"),
    col("state_ciphertext", "bytes"),
    created(),
    pk("org_id", "session_id", "sequence"),
    fk("fk_agent_checkpoint_session", ("org_id", "session_id"), "agent_sessions", ("org_id", "id")),
)

agent_approvals = sa.Table(
    "agent_approvals",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("approval_id"),
    col("subject_kind"),
    col("subject_ref"),
    col("status", default="'pending'"),
    col("reason", default="''"),
    sa.Column("rule_json", _JSON, nullable=True),
    sa.Column("hunks_json", _JSON, nullable=True),
    col("requested_seq", "bigint"),
    col("decided_by", "uuid", nullable=True),
    col("decided_at", "time", nullable=True),
    col("expires_at", "time"),
    created(),
    pk("org_id", "session_id", "approval_id"),
    fk("fk_agent_approval_session", ("org_id", "session_id"), "agent_sessions", ("org_id", "id")),
)

agent_effects = sa.Table(
    "agent_effects",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("effect_id"),
    col("phase"),
    col("kind"),
    col("payload_ciphertext", "bytes"),
    col("payload_bytes", "int"),
    created(),
    pk("org_id", "session_id", "effect_id", "phase"),
    fk("fk_agent_effect_session", ("org_id", "session_id"), "agent_sessions", ("org_id", "id")),
)

agent_checkpoints = sa.Table(
    "agent_checkpoints",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("cp_number", "int"),
    col("revision", "bigint"),
    col("boundary_seq", "bigint"),
    col("turn", "int"),
    col("ref_ciphertext", "bytes"),
    created(),
    pk("org_id", "session_id", "cp_number"),
    uq("uq_agent_checkpoint_revision", "org_id", "session_id", "revision"),
    fk(
        "fk_agent_checkpoint2_session",
        ("org_id", "session_id"),
        "agent_sessions",
        ("org_id", "id"),
    ),
)

agent_audit_events = sa.Table(
    "agent_audit_events",
    md,
    orgid(),
    col("seq", "bigint"),
    col("session_id", "uuid", nullable=True),
    col("principal_id", "uuid", nullable=True),
    col("kind"),
    col("subject"),
    col("detail"),
    col("prev_hash"),
    col("event_hash"),
    col("at", "time"),
    pk("org_id", "seq"),
)

agent_kill_switches = sa.Table(
    "agent_kill_switches",
    md,
    col("scope"),
    col("engaged", "bool", default="false"),
    col("reason", default="''"),
    col("set_by", "uuid", nullable=True),
    col("updated_at", "time", default="clock_timestamp()"),
    pk("scope"),
)

agent_rate_buckets = sa.Table(
    "agent_rate_buckets",
    md,
    orgid(),
    col("principal_id", "uuid"),
    col("bucket"),
    sa.Column("tokens", sa.Float, nullable=False),
    col("updated_at", "time", default="clock_timestamp()"),
    pk("org_id", "principal_id", "bucket"),
)

agent_daily_spend = sa.Table(
    "agent_daily_spend",
    md,
    orgid(),
    sa.Column("day", sa.Date, nullable=False),
    col("cost_micros", "bigint", default="0"),
    pk("org_id", "day"),
)

agent_spend_reservations = sa.Table(
    "agent_spend_reservations",
    md,
    orgid(),
    col("session_id", "uuid"),
    col("effect_id"),
    col("reserved_micros", "bigint"),
    col("settled_micros", "bigint", nullable=True),
    col("state", default="'reserved'"),
    col("estimated", "bool", default="false"),
    created(),
    col("settled_at", "time", nullable=True),
    pk("org_id", "session_id", "effect_id"),
    ck("ck_agent_reservation_state", "state IN ('reserved','settled','released')"),
)

usage_events = sa.Table(
    "usage_events",
    md,
    orgid(),
    col("id", "uuid"),
    col("principal_id", "uuid", nullable=True),
    col("repository_id", "uuid", nullable=True),
    col("session_id", "uuid", nullable=True),
    col("source"),
    col("source_id"),
    col("meter"),
    col("quantity", "bigint"),
    col("unit"),
    col("unit_cost_micros", "bigint", nullable=True),
    col("cost_micros", "bigint", default="0"),
    col("model_id", nullable=True),
    col("profile", nullable=True),
    col("occurred_at", "time", default="clock_timestamp()"),
    pk("org_id", "id"),
    uq("uq_usage_event", "org_id", "source", "source_id", "meter"),
)


user_preferences = sa.Table(
    "user_preferences",
    md,
    col("principal_id", "uuid"),
    col("kind"),
    col("content"),
    col("revision", "int"),
    col("updated_at", "time", default="clock_timestamp()"),
    pk("principal_id", "kind"),
)
