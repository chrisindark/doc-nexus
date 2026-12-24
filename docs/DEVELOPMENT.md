# doc-nexus Development Guide

This guide covers developer workflows, local setup, test execution, database migrations, and code quality standards.

---

## 1. Local Setup

### Prerequisites
- Python 3.11–3.14
- [Poetry](https://python-poetry.org/)

### Quick Setup
```bash
# 1. Clone repository and install dependencies
git clone <repo-url> doc-nexus
cd doc-nexus
poetry install

# 2. Configure local environment (optional; defaults fall back to app/.env.example)
cp app/.env.example app/.env.local

# 3. Apply local database migrations
poetry run alembic upgrade head

# 4. Start development server (requires the inference sidecar at INFERENCE_BASE_URL)
poetry run uvicorn app.main:app --reload --port 8000
```

---

## 2. Testing & Quality Gates

Run all quality checks before pushing changes:

```bash
# 1. Lint and style checks
poetry run ruff check .

# 2. Automatically fix lint errors
poetry run ruff check --fix .

# 3. Verify documentation capability truth
poetry run python scripts/check_doc_capabilities.py

# 4. Run full test suite
poetry run pytest -v

# 5. Run specific test suites
poetry run pytest tests/test_api_isolation.py -v
poetry run pytest tests/test_verbatim_markdown.py -v
```

---

## 3. Database Migrations (Alembic)

When modifying database entities in `app/db/models.py`:

```bash
# Generate a new migration revision
poetry run alembic revision --autogenerate -m "add_column_name"

# Inspect the generated file under alembic/versions/

# Apply migration to local database
poetry run alembic upgrade head

# Roll back migration if needed
poetry run alembic downgrade -1
```

---

## 4. Docker Deployment

Launch Postgres, Qdrant, migrations, and the API:

```bash
export DB_APP_PASSWORD=change-me-in-production
docker compose up --build
```
- API Endpoint: `http://localhost:8000`
- Swagger UI: `http://localhost:8000/docs`
- Qdrant Dashboard: `http://localhost:6333/dashboard`

The `migrate` service runs `alembic upgrade head` as the Postgres owner, provisions the
least-privilege `doc_nexus_app` role, and forces RLS before the API starts as that role.

---

## 5. Development Invariants
- **Always Scope by Tenant**: Ensure every new endpoint and database query scopes data access by `tenant_id`.
- **Verbatim Guarantees**: Never introduce generative rephrasing or lossy text mutations in retrieval pathways.
- **Fast Tests**: Tests must use in-memory SQLite and deterministic mock embeddings (`DeterministicMockEmbeddingService`) rather than remote services or live models.
