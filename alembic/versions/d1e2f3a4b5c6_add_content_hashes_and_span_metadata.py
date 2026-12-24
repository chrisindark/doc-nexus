"""add_content_hashes_and_span_metadata

Revision ID: d1e2f3a4b5c6
Revises: c4d5e6f7a8b9
Create Date: 2026-12-24 12:00:00

Adds SHA-256 hashes for raw uploads and canonical extracted text used by
span verification and ingestion deduplication.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1e2f3a4b5c6"
down_revision: str | Sequence[str] | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("content_sha256", sa.String(length=64), nullable=True))
    op.add_column(
        "documents",
        sa.Column("extracted_text_sha256", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_doc_tenant_content_sha",
        "documents",
        ["tenant_id", "content_sha256"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_doc_tenant_content_sha", table_name="documents")
    op.drop_column("documents", "extracted_text_sha256")
    op.drop_column("documents", "content_sha256")
