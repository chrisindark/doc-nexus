# Changelog

All notable changes to `doc-nexus` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-24

### Added
- **Span-Verifiable Verbatim Claims**: Chunks and claims now carry `start_char` / `end_char`, `source_sha256`, and documents store `content_sha256` + `extracted_text_sha256`. Added `GET /api/v1/documents/{document_id}/span` for independent hash verification.
- **Span-Preserving Chunker**: Rewrote chunking to emit exact source slices with offsets for TXT, Markdown, HTML, and PDF canonical text.
- **Ingestion Deduplication**: Identical content in the same tenant/product/subject scope returns the existing document without duplicating vectors.
- **Per-Tenant Qdrant Index**: `tenant_id` payload index uses `KeywordIndexParams(is_tenant=True)` with keyword fallback; indexes are ensured for existing collections too.
- **Hardening**: Path-safe tenant/product validation, sanitized upload filenames, configurable max upload size, explicit CORS origins, startup inference verification, client cleanup, and 503 error handling for unavailable inference.
- **RLS + Docker**: Forced Postgres RLS, least-privilege grants, no hardcoded DB password, Compose `migrate` service, and `.dockerignore` excluding secrets/data/caches.
- **Celery Alignment**: Celery worker now uses the shared inference embedding service (dense + sparse) instead of a different local vector space.
- **Event-Loop Hygiene**: Parsing, embedding, Qdrant search/upsert, chunking, span merging, and claim extraction are offloaded with `asyncio.to_thread`.
- **Reranker Semantics**: Prefer raw `score_raw` when present, preserve span metadata, and mark degraded rerank results.
- **Retrieval Eval Harness**: Added `tests/eval/` with a 120-query golden set and assertions for recall@5, MRR@10, claim exactness, expected claim recall, abstention precision, character budget, and p95 latency; regenerate with `scripts/build_eval_golden.py`.
- **Migrations**: `d1e2f3a4b5c6` adds content hashes and hash index.

### Fixed
- Path traversal via tenant/product headers or filenames.
- Synthetic chunk stitching across non-contiguous spans and cross-document deduplication in `SpanMerger`.
- Event-loop blocking on query and ingestion paths.
- Stale search hits on deletion by deleting vectors before metadata and propagating vector failures.
- Partial job status updates (`chunks_created=0` now persisted) and orphaned async task references.
- Documentation drift in API reference, configuration, and architecture docs.

## [0.1.0] - 2026-10-27

### Added
- **API Controllers**: Enabled v1 API endpoints for document ingestion, job status inspection, document lifecycle CRUD, and verbatim extractive queries.
- **Verbatim Claims Extractor**: Implemented `VerbatimClaimExtractor` for deterministic, unmutated sentence extraction matching source character offsets.
- **Markdown Parser**: Structured markdown parser preserving headings, lists, code fences, and section paths.
- **Document Lifecycle & Deletion**: Added `GET /api/v1/documents`, `GET /api/v1/documents/{document_id}`, and `DELETE /api/v1/documents/{document_id}` with cascading Qdrant point deletions.
- **Multi-Tenant Isolation**: Hard `tenant_id` filtering enforced across relational database queries and Qdrant vector searches.
- **Database Migrations**: Initial Alembic baseline migration for `documents` and `ingestion_jobs` tables.
- **Logging & Tracing**: Correlation ID ASGI middleware with contextvar-aware colored logger.
