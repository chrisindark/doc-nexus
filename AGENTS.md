# Instructions for Coding Agents (doc-nexus)

## Non-Negotiable Invariants
1. **Verification Before Completion**: Never mark tasks done without running tests and lint (`poetry run ruff check . && poetry run pytest -v`).
2. **Single Bounded Priority Focus**: Implement one bounded priority item at a time from `PRIORITIES.md`. Do not attempt the whole backlog in one turn.
3. **Security & Tenant Isolation**: Zero-trust multi-tenancy on every query and data access path (`X-Tenant-ID` header required; hard Qdrant filter). Never leak data across tenants or embed credentials in code.
4. **Verbatim Extractive Guarantee**: Every returned claim must be an exact, unmutated character substring of the source document (`original[start:end]`). No LLM rephrasing or generative rewriting.
5. **Check docs/limitations.md**: Do not attempt to fix or implement known architectural limitations or out-of-scope capabilities silently.

## Progressive Disclosure & Skills
Instead of ingesting large documentation files upfront, load the specific skill matching your task:
- `test-and-verify`: Step-by-step test execution, linting, and quality gates (`.agents/skills/test-and-verify/SKILL.md`)
- `add-route`: Adding API endpoints, schemas, controllers, and dependency injection (`.agents/skills/add-route/SKILL.md`)
- `add-parser`: Adding new document formats to parser registry (`.agents/skills/add-parser/SKILL.md`)
- `db-migration`: Managing SQLAlchemy models and Alembic migrations (`.agents/skills/db-migration/SKILL.md`)

## Quick Architecture Map
- Entry Point & App Factory: `app/main.py`
- Controllers & Headers: `app/api/v1/`, `app/api/dependencies.py`
- Ingestion & Verbatim Services: `app/services/ingest_service.py`, `app/services/verbatim_extractor.py`, `app/services/parsers/`
- Query & Vector Storage: `app/services/query_service.py`, `app/services/qdrant/`
- Persistence & Database: `app/db/models.py`, `alembic/versions/`
- Active Priorities: `PRIORITIES.md`
- Documentation Hub: `docs/README.md` (ADRs in `docs/adr/`)

## Verification Cheatsheet
- Lint & format check: `poetry run ruff check .`
- Auto-fix lint: `poetry run ruff check --fix .`
- Doc capability truth check: `poetry run python scripts/check_doc_capabilities.py`
- Full test suite: `poetry run pytest -v`
- Targeted test: `poetry run pytest tests/test_api_isolation.py -v`
- Dev server: `poetry run uvicorn app.main:app --reload --port 8000`
