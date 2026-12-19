"""Track handled agent wakeups and grant the local worker delivery access."""

from alembic import op

revision = "0066_agent_wakeup_delivery"
down_revision = "0065_agent_wakeups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        SET LOCAL lock_timeout = '5s';
        ALTER TABLE public.agent_wakeups ADD COLUMN handled_at timestamptz;
        CREATE INDEX ix_agent_wakeups_pending
            ON public.agent_wakeups (created_at, org_id, session_id, event_seq)
            WHERE handled_at IS NULL;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'p2_broker') THEN
                GRANT SELECT, UPDATE (handled_at) ON public.agent_wakeups TO p2_broker;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE public.agent_wakeups IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.agent_wakeups WHERE handled_at IS NOT NULL) THEN
                RAISE EXCEPTION 'agent wakeup delivery history must be preserved';
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'p2_broker') THEN
                REVOKE SELECT, UPDATE (handled_at) ON public.agent_wakeups FROM p2_broker;
            END IF;
        END $$;
        DROP INDEX public.ix_agent_wakeups_pending;
        ALTER TABLE public.agent_wakeups DROP COLUMN handled_at;
    """)
