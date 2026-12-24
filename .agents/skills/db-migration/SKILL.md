---
name: db-migration
description: Guide for updating SQLAlchemy models, generating Alembic revisions, and migrating SQLite/PostgreSQL schemas in doc-nexus.
---

# Database Migrations with Alembic

Doc-nexus persists relational metadata (`Document`, `IngestionJob`) via async SQLAlchemy 2.

## 1. Schema & Migration Rules
- Models live in `app/db/models.py` (`Base = declarative_base()`).
- Migrations live in `alembic/versions/`.
- `alembic/env.py` binds to `Base.metadata` for autogenerate support.
- **Tenant ID Column**: Every entity must include a non-nullable `tenant_id = Column(String(36), nullable=False, index=True)`.
- Use composite indexes where queries filter together (e.g. `(tenant_id, product_id, subject)`).

## 2. Generating & Running Migrations
```bash
# Generate new migration after editing app/db/models.py:
poetry run alembic revision --autogenerate -m "describe_change"

# Review the generated file in alembic/versions/!

# Apply migration:
poetry run alembic upgrade head

# Downgrade one revision (if rolling back):
poetry run alembic downgrade -1
```

## 3. Verification
Verify relational CRUD and database services:
```bash
poetry run pytest tests/test_ingest_refactor.py -v
```
