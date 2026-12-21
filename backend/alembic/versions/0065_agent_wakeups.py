"""Durable wakeups for agent commands."""

from alembic import op

revision = "0065_agent_wakeups"
down_revision = "0064_bundle_file_facts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        SET LOCAL lock_timeout = '5s';
        CREATE TABLE public.agent_wakeups (
            org_id uuid NOT NULL,
            session_id uuid NOT NULL,
            event_seq bigint NOT NULL,
            created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (org_id, session_id, event_seq),
            CONSTRAINT fk_agent_wakeup_event FOREIGN KEY (org_id, session_id, event_seq)
                REFERENCES public.agent_events (org_id, session_id, seq) ON DELETE CASCADE
        );
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'p2_api') THEN
                GRANT INSERT ON public.agent_wakeups TO p2_api;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'codespy_app') THEN
                GRANT INSERT ON public.agent_wakeups TO codespy_app;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE public.agent_wakeups IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.agent_wakeups) THEN
                RAISE EXCEPTION 'agent wakeups must be preserved';
            END IF;
        END $$;
        DROP TABLE public.agent_wakeups;
    """)
