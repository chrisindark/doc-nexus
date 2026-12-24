# doc-nexus Documentation Directory

Welcome to the canonical documentation for **doc-nexus**, a multi-tenant document ingestion and verbatim claim retrieval API service.

| Document | Description |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Multi-tenancy boundaries, component topology, ingestion lifecycle, and tri-store contracts. |
| [API_REFERENCE.md](API_REFERENCE.md) | Endpoints, headers (`X-Tenant-ID`), schemas, request/response models, and status codes. |
| [CONFIGURATION.md](CONFIGURATION.md) | Environment variables, defaults, vector store configurations, and runtime settings. |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Local setup, testing, linting, Alembic migrations, and debugging workflows. |
| [ROADMAP.md](ROADMAP.md) | Phased milestones (M0 through M5), deliverables, and Definition of Done. |
| [limitations.md](limitations.md) | Anti-hallucination guardrails, intentional architectural constraints, and deferred features. |
| [capability-evidence.json](capability-evidence.json) | Machine-verifiable registry tying documented features to source code symbols and tests. |
| [adr/](adr/) | Architectural Decision Records documenting foundational technical choices. |

---

## System Overview

`doc-nexus` accepts document uploads (Markdown, PDF, HTML, TXT), persists metadata in async SQL, parses and chunks texts with lossless character offsets, computes embeddings via Sentence Transformers, and stores vectors in Qdrant with hard tenant isolation.

```text
External Client
       │  Headers: X-Tenant-ID, X-Product-ID
       ▼
FastAPI Router (Tenant Scoping)
  ├── POST /api/v1/ingest ──► Async Ingestion Pipeline (Parser -> Chunker -> Qdrant)
  ├── GET  /api/v1/status/{job_id} ──► Ingestion Job Status
  ├── POST /api/v1/query ──► Qdrant Hybrid Search -> Verbatim Claim Extractor
  └── GET/DELETE /api/v1/documents/{id} ──► Document Lifecycle & Cascade Delete
```

## Fast Agent Orientation
- **Entry point**: `app/main.py:app` with lifespan in `init_db`.
- **Controllers**: `app/api/v1/` (`ingest_controller.py`, `query_controller.py`, `status_controller.py`, `document_controller.py`).
- **Dependencies & Tenant Auth**: `app/api/dependencies.py` (`get_tenant_id`, `get_product_id`).
- **Domain Services**: `app/services/ingest_service.py`, `app/services/query_service.py`, `app/services/verbatim_extractor.py`.
- **Active Priorities**: [`PRIORITIES.md`](../PRIORITIES.md).
