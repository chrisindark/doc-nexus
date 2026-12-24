# doc-nexus

**doc-nexus** is a high-performance, multi-tenant document ingestion and retrieval API service built with FastAPI, Qdrant, and a shared inference sidecar. It is designed as an integration hook for external products to upload documents (PDF, MD, HTML, TXT) and query them with strict tenant isolation and span-verifiable verbatim claims.

> 🗺️ **Roadmap & Milestones**: See [ROADMAP.md](ROADMAP.md) for the phased architecture roadmap, focusing on **Markdown (.md) files only and verbatim claim retrieval** for the first full working version (MVP).
> It also records the architecture decision records: **ADR-001** keeps Qdrant as the vector store (adding hybrid dense+sparse retrieval), **ADR-002** defers the graph database behind a `BaseGraphStore` port until a measured need exists, **ADR-003** makes span-exact chunking a Milestone 1 blocker, and **ADR-004** defines a disposable retrieval-strategy lab so chunk-vs-claim variants can be measured and the losers deleted.

---

## Key Features

- **Strict Multi-Tenancy**: Zero-trust routing via `X-Tenant-ID` header. Product A never retrieves documents belonging to Product B. Every Qdrant search is forced through a `tenant_id` must-condition.
- **Span-Verifiable Verbatim Claims**: Claims and chunks carry `start_char` / `end_char` offsets and `source_sha256`, and `GET /api/v1/documents/{document_id}/span` re-extracts canonical source text to independently verify hashes. Parsers and the chunker preserve exact slices; span merging never synthesizes non-contiguous text.
- **Path-Safe Upload Storage**: Tenant/product identifiers are validated and uploads are stored under server-generated filenames inside the configured storage root with a configurable maximum upload size.
- **Hierarchical Scoping**: Supports sub-scoping by `product_id` and document `subject` (e.g. `billing`, `api-docs`), plus optional restriction to explicit `document_ids`.
- **Multi-Format Parsing** (registry-based, falls back to content-type then plain text):
  - **PDF**: Page-by-page extraction preserving page metadata via `pypdf`.
  - **HTML**: Boilerplate, script, and style stripping via `BeautifulSoup4`.
  - **Markdown**: Header and section-aware parsing via `markdown`.
  - **Plain Text / CSV / JSON**: Clean UTF-8 text ingestion.
- **Asynchronous Ingestion**: Uploads are accepted immediately (`202 Accepted`) and processed in the background. Three pluggable dispatch modes via `trigger_type`:
  - `background` — FastAPI `BackgroundTasks` (default)
  - `async` — standalone `asyncio.create_task`
  - `celery` — distributed Celery worker with automatic fallback to asyncio if the broker is unavailable
- **Vector Database**: **Qdrant** with payload keyword indexes on `tenant_id`, `product_id`, `subject`, and `document_id`. Supports embedded in-memory mode for dev/testing and remote Qdrant clusters for production.
- **Dual Embeddings via Inference Sidecar**: Dense (`all-MiniLM-L6-v2`, 384-dim) and BM25-style sparse vectors are served by the shared inference platform (`INFERENCE_BASE_URL`), with a deterministic mock for `PYTHON_ENV=test`. The Celery worker uses the same embedding service as the API.
- **Relational Metadata Store**: Async SQLAlchemy 2 + SQLite (`documents`, `ingestion_jobs` tables) with composite indexes per tenant/product/subject.
- **Observability**: Correlation-ID middleware (`X-Correlation-ID` echoed on responses), colored structured logs with request timing, and a `/health` endpoint.
- **Storage Layout**: Uploaded files are persisted under `data/uploads/{tenant_id}/{product_id}/{timestamp}_{uuid}_{sanitized_filename}`. Re-ingesting identical content in the same tenant/product/subject scope returns the existing document without duplicating vectors.

---

## Architecture Flow

```
External Client (Product A)
       │  Headers: X-Tenant-ID: tenant_123, X-Product-ID: prod_abc
       ▼
 FastAPI Router (Tenant Boundary Check)
  ├── POST /api/v1/ingest ──► Saves file ──► Enqueues Job ──► Background Worker
  │                                                                 │
  │                                         ┌───────────────────────┘
  │                                         ▼
  │                                   Parser Engine (PDF, HTML, MD, TXT)
  │                                         │
  │                                         ▼
  │                                   Recursive Chunker (exact spans)
  │                                         │
  │                                         ▼
  │                                 Inference Sidecar (dense + sparse)
  │                                         │
  │                                         ▼
  │                                 Qdrant Vector Store
  │                                 (Payload tagged with tenant_id)
  │
  ├── GET /api/v1/status/{job_id} ──► Checks Job Status (tenant-scoped)
  │
  └── POST /api/v1/query ──────────► Enforces tenant_id filter on Qdrant
                                    Returns ranked semantic chunks
```

---

## Project Structure

```
app/
├── main.py                  # App factory, lifespan, CORS, middleware, router wiring
├── config.py                # Pydantic Settings (loads app/.env.{PYTHON_ENV})
├── api/
│   ├── dependencies.py      # DI providers + X-Tenant-ID / X-Product-ID header deps
│   └── v1/
│       ├── ingest_controller.py   # POST /ingest
│       ├── status_controller.py   # GET /status/{job_id}
│       ├── document_controller.py # GET/DELETE /documents + /span verification
│       └── query_controller.py    # POST /query
├── core/
│   ├── middleware.py        # CorrelationIdMiddleware + TenantContextMiddleware
│   ├── validation.py        # Path-safe tenant/product/filename validation
│   ├── logger.py            # Colored formatter + correlation ID contextvar
│   └── celery_app.py        # Celery client + process_document_job task
├── db/
│   ├── database.py          # Async engine, session factory, SQLite-only create_all
│   └── models.py            # Document, IngestionJob (hashes + metadata)
├── schemas/                 # Pydantic request/response models (ingest, query, document)
└── services/
    ├── ingest_service.py    # End-to-end ingestion lifecycle + task dispatch
    ├── query_service.py     # Embed → tenant-filtered search → response
    ├── chunker.py           # Span-preserving chunker (500 chars, 100 overlap)
    ├── span_merger.py       # Same-document dedupe + contiguous-only span merge
    ├── verbatim_extractor.py# Offset-preserving verbatim claim extraction
    ├── db_service.py        # DatabaseService session wrapper
    ├── parsers/             # base, factory, pdf, html, markdown, text
    ├── embeddings/          # base, sentence_transformer (+ mock), inference
    └── qdrant/              # base, qdrant_client_service, document_chunks_collection
tests/                       # pytest-asyncio suite (isolation, spans, security, hardening, ...)
alembic/                     # Migrations incl. RLS, content hashes, span metadata
```

---

## API Endpoints

> **Note:** All v1 endpoints are registered and active under `/api/v1` with full multi-tenant isolation. Detailed request and response documentation is maintained in [`docs/API_REFERENCE.md`](docs/API_REFERENCE.md).

### 1. Ingest Document
`POST /api/v1/ingest` (HTTP `202 Accepted`)

**Headers**:
- `X-Tenant-ID`: `tenant_123` (Required)
- `X-Product-ID`: `prod_crm` (Optional, can also be passed in form data)

**Form Data**:
- `file`: `[File binary]`
- `product_id`: `prod_crm`
- `subject`: `billing` (optional)
- `metadata`: `{"department": "finance"}` (optional JSON string)
- `trigger_type`: `background` | `async` | `celery` (optional, default `background`)

**Response**:
```json
{
  "job_id": "c1f75960-934c-47ea-a2b1-5dfd35e18239",
  "status": "pending",
  "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
  "tenant_id": "tenant_123",
  "product_id": "prod_crm",
  "filename": "payment_terms.pdf",
  "created_at": "2026-10-07T12:00:00Z"
}
```

---

### 2. Check Job Status
`GET /api/v1/status/{job_id}` (HTTP `200 OK`)

**Headers**:
- `X-Tenant-ID`: `tenant_123` (Required)

**Response**:
```json
{
  "job_id": "c1f75960-934c-47ea-a2b1-5dfd35e18239",
  "status": "completed",
  "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
  "tenant_id": "tenant_123",
  "product_id": "prod_crm",
  "chunks_created": 14,
  "error_message": null,
  "created_at": "2026-10-07T12:00:00Z",
  "completed_at": "2026-10-07T12:00:02Z"
}
```

Job status lifecycle: `pending` → `processing` → `completed` | `failed`.

---

### 3. Query Documents
`POST /api/v1/query` (HTTP `200 OK`)

**Headers**:
- `X-Tenant-ID`: `tenant_123` (Required)
- `X-Product-ID`: `prod_crm` (Optional fallback)

**Body**:
```json
{
  "query": "What is the policy for invoice refunds?",
  "top_k": 5,
  "filters": {
    "product_id": "prod_crm",
    "subject": "billing"
  }
}
```

**Response**:
```json
{
  "query": "What is the policy for invoice refunds?",
  "tenant_id": "tenant_123",
  "results": [
    {
      "chunk_id": "7878d654-e699-4d64-be2f-2c6386ea880a",
      "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
      "score": 0.892,
      "text": "Refund requests submitted within 30 days are processed automatically...",
      "start_char": 41,
      "end_char": 110,
      "source_sha256": "…",
      "metadata": {
        "tenant_id": "tenant_123",
        "product_id": "prod_crm",
        "subject": "billing",
        "page_number": 2,
        "filename": "payment_terms.pdf"
      }
    }
  ],
  "claims": [
    {
      "exact_claim": "Refund requests submitted within 30 days are processed automatically.",
      "confidence_score": 0.892,
      "start_char": 41,
      "end_char": 110,
      "source_sha256": "…"
    }
  ],
  "total_results": 1
}
```

### 4. Verify a Source Span
`GET /api/v1/documents/{document_id}/span?start=41&end=110&expected_sha256=…`

Returns the exact canonical source slice plus `span_sha256`, `source_sha256`, and `verified`. For HTML/PDF the span refers to deterministic extracted canonical text; `extracted_text_sha256` identifies that text.

---

### System Endpoints

| Method | Path       | Description                        |
|--------|------------|------------------------------------|
| GET    | `/`        | App name banner                    |
| GET    | `/health`  | Health/version check               |

---

## Quickstart

### Prerequisites
- Python 3.11+ (3.11–3.14)
- [Poetry](https://python-poetry.org/) or [Docker](https://www.docker.com/)

### 1. Configure the environment

```bash
cp app/.env.example app/.env.local
```

If `app/.env.local` is absent and `PYTHON_ENV=local`, the app logs a warning and loads
`app/.env.example` defaults. Leave `QDRANT_URL` empty/commented to use the embedded
in-memory Qdrant instance. The API requires the inference sidecar at `INFERENCE_BASE_URL`
for dense/sparse embeddings and reranking; startup verifies it unless
`VERIFY_INFERENCE_ON_STARTUP=false`. Set `PYTHON_ENV=test` to use deterministic mocks.

### 2. Running with Poetry

```bash
# Install dependencies
poetry install

# Apply database migrations (also required for the local SQLite DB after schema changes)
poetry run alembic upgrade head

# Start the FastAPI server
poetry run uvicorn app.main:app --reload --port 8000
```

By default, without a `QDRANT_URL`, an embedded in-memory Qdrant instance is used, enabling instant local development with zero external dependencies.

---

### Running with Docker Compose (Postgres + Qdrant + API)

```bash
export DB_APP_PASSWORD=change-me-in-production
docker compose up --build
```

The Compose stack runs an owner-role `migrate` service (`alembic upgrade head`) that
creates the non-owner `doc_nexus_app` role and enables forced Postgres RLS before the API
starts as that role. `POSTGRES_PASSWORD` defaults to `postgres` for local use.

- API Server: `http://localhost:8000`
- Interactive OpenAPI Docs: `http://localhost:8000/docs`
- Qdrant Dashboard: `http://localhost:6333/dashboard`

---

### Running Tests

```bash
poetry run pytest -v
```

### Linting

```bash
poetry run ruff check .
poetry run ruff check --fix .
```

---

## Configuration Reference

All settings live in `app/config.py` (Pydantic Settings) and are loaded from `app/.env.{PYTHON_ENV}`.

| Variable | Default | Purpose |
|---|---|---|
| `PYTHON_ENV` | `local` | Selects env file: `app/.env.local`, `.env.staging`, ... |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/doc_nexus.db` | Async SQLAlchemy URL |
| `STORAGE_DIR` | `./data/uploads` | Uploaded file root |
| `MAX_UPLOAD_SIZE_BYTES` | `10485760` | Maximum accepted upload size |
| `QDRANT_URL` | *(none → embedded)* | Qdrant server URL |
| `QDRANT_COLLECTION_NAME` | `doc_nexus_chunks` | Vector collection name |
| `INFERENCE_BASE_URL` | `http://localhost:7997` | Shared inference sidecar URL |
| `VERIFY_INFERENCE_ON_STARTUP` | `true` | Fail startup when the sidecar is unavailable |
| `EMBEDDING_MODEL_NAME` | `all-MiniLM-L6-v2` | Embedding model expected from the sidecar |
| `EMBEDDING_DIMENSION` | `384` | Vector size |
| `CORS_ORIGINS` | *(empty → disabled)* | Comma-separated explicit CORS origins |
| `RERANKER_CONFIDENCE_THRESHOLD` | `0.35` | Cross-encoder abstention threshold |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `500` / `100` | Span-preserving chunker parameters |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker (read from env directly) |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/1` | Celery results |

---

## Current Status & Verification

Current snapshot of the repo:

- **v1 routers enabled**: `ingest_controller`, `status_controller`, `query_controller`, and `document_controller` are registered and fully functional under `/api/v1`.
- **Verbatim Claims & Markdown MVP**: `MarkdownParser` preserves heading hierarchies and exact section offsets; `VerbatimClaimExtractor` extracts exact, unmutated claim slices with `start_char`/`end_char`/`source_sha256` provenance.
- **Document Lifecycle**: `GET /api/v1/documents`, `GET /api/v1/documents/{document_id}`, `GET /api/v1/documents/{document_id}/span`, and `DELETE /api/v1/documents/{document_id}` (with cascading Qdrant point deletion) are implemented.
- **Hardening**: Path-safe validation, upload size limits, explicit CORS configuration, inference startup verification, event-loop offload via `asyncio.to_thread`, ingestion deduplication, and safe span-only merging are in place.
- **Test status**: 50 passed, 0 failed across isolation, parser, chunker, verbatim, hardening, security, and retrieval eval tests (120 golden queries: recall@5/MRR/claim_exactness/abstention/latency).
- **Ruff status**: 0 errors (`poetry run ruff check .` clean).
- **Alembic**: Configured in `alembic/env.py` with baseline, RLS, and content-hash migrations; verify with `poetry run alembic upgrade head`.
- **Celery is optional**: The app imports `celery` for the `celery` trigger mode, with automatic fallback to asyncio when Redis is absent.
- **Active Priorities**: Tracked in [`PRIORITIES.md`](PRIORITIES.md).
- **Documentation**: Comprehensive guides and ADRs located in [`docs/`](docs/).
