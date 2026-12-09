import os

from alembic import context
from app.core.database_config import DatabaseSettings
from app.db.base import Base
from app.db.migration_version import ensure_revision_capacity
from app.models import index_tables, phase2_tables, phase3_tables, scan_tables, tables  # noqa: F401
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

settings = DatabaseSettings()
url = context.config.attributes.get("connection_url") or settings.migration_url
# Migrations run only against a local database unless the one-off hosted migration task opts in
# explicitly. The opt-in value is not a secret; it exists so no other process can migrate a remote
# database by accident.
_REMOTE_OK = os.environ.get("CODESPY_ALLOW_REMOTE_MIGRATION") == "hosted-demo-one-off"
if url.host not in {"127.0.0.1", "localhost", "::1"} and not _REMOTE_OK:
    raise ValueError("Phase 1 migrations require a local PostgreSQL destination")
engine = create_engine(
    url,
    poolclass=NullPool,
    hide_parameters=True,
    connect_args={"options": "-c timezone=UTC -c statement_timeout=60000 -c lock_timeout=5000"},
)
with engine.connect() as connection:
    version = connection.scalar(text("SHOW server_version_num"))
    extensions = set(connection.scalars(text("SELECT extname FROM pg_extension")))
    connection.rollback()
    if (
        not 160000 <= int(version) < 170000
        or not {"vector", "pg_trgm", "citext", "uuid-ossp"} <= extensions
    ):
        raise RuntimeError("PostgreSQL 16 and provisioned extensions required")
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
        version_table_schema="public",
    )
    with context.begin_transaction():
        ensure_revision_capacity(connection)
        context.run_migrations()
engine.dispose()
