"""enable_postgres_rls

Revision ID: c4d5e6f7a8b9
Revises: 8bc0d40a1d64
Create Date: 2026-11-06 00:48:00

Provisions the non-owner application role (doc_nexus_app) and enables
kernel-enforced Row-Level Security (RLS) on multi-tenant tables.
"""

import os
import re
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4d5e6f7a8b9"
down_revision: str | Sequence[str] | None = "8bc0d40a1d64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_APP_ROLE = os.getenv("DB_APP_ROLE", "doc_nexus_app")
_RLS_TABLES = ("documents", "ingestion_jobs")

_TENANT_POLICY = """
CREATE POLICY {name} ON {table}
  USING (
    current_setting('app.rls_system', true) = 'on'
    OR tenant_id = current_setting('app.current_tenant', true)
  )
  WITH CHECK (
    current_setting('app.rls_system', true) = 'on'
    OR tenant_id = current_setting('app.current_tenant', true)
  );
"""


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    _provision_app_role()
    _enable_rls()


def _provision_app_role() -> None:
    if not _ROLE_RE.match(_APP_ROLE):
        raise RuntimeError(f"Invalid DB_APP_ROLE identifier: {_APP_ROLE!r}")

    password = os.getenv("DB_APP_PASSWORD")
    if not password:
        raise RuntimeError(
            "DB_APP_PASSWORD must be set when provisioning the Postgres application role."
        )
    escaped_password = password.replace("'", "''")

    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM pg_catalog.pg_roles WHERE rolname = '{_APP_ROLE}'
            ) THEN
                CREATE ROLE {_APP_ROLE} LOGIN PASSWORD '{escaped_password}';
            END IF;
        END
        $$;
        """
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            EXECUTE format(
                'GRANT CONNECT ON DATABASE %I TO {_APP_ROLE}', current_database()
            );
        END
        $$;
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {_APP_ROLE};")
    tables = ", ".join(_RLS_TABLES)
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO {_APP_ROLE};"
    )


def _enable_rls() -> None:
    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(
            _TENANT_POLICY.format(
                name=f"{table}_tenant_isolation",
                table=table,
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in _RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.execute(f"DROP ROLE IF EXISTS {_APP_ROLE};")
