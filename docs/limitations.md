# doc-nexus Limitations & Anti-Hallucination Boundaries

This document catalogs intentional architectural boundaries, deferred capabilities, and known constraints in `doc-nexus`. It serves as an anti-hallucination guardrail for coding agents.

---

## 1. Intentional Architectural Boundaries

### Verbatim Extractive Q&A Only (No Generative Rewriting)
`doc-nexus` guarantees that every returned answer claim is an unmutated, character-for-character slice of the canonical extracted source text (`canonical_text[start_char:end_char]`). Offsets and hashes are returned on every claim, and `GET /api/v1/documents/{document_id}/span` independently re-extracts and verifies spans. Generative summarization, LLM rephrasing, and hallucinated synthetic text are strictly out of scope for the core query API.

- **Canonical Text Basis**: For TXT/Markdown, canonical text is the decoded UTF-8 source content (`content_sha256` hashes raw upload bytes). For HTML and PDF, parsing strips markup/layout and extracts text deterministically; claim offsets are relative to that extracted text, identified by `extracted_text_sha256`, not raw HTML/PDF bytes.

### Strict Multi-Tenancy Boundary
`X-Tenant-ID` is non-negotiable. Every database query, vector search, and background task must enforce hard tenant scoping. Cross-tenant leakage or fallback to unpartitioned search is considered a critical security failure.

### Tri-Store Separation of Concerns
Each storage engine owns exactly one source of truth:
- **Async SQL (SQLite/PostgreSQL)**: Document records, job statuses, hashes, and ownership metadata.
- **Qdrant Vector Database**: Vector embeddings, chunk texts, and tenant-scoped search payloads.
- **Graph Store (Future)**: Document section hierarchies and reference links. Chunk text and vector embeddings are never stored in the graph.

### Stateless Query Lifecycle
Conversation state, chat session history, and dialogue turns belong to upstream client applications, not `doc-nexus`.

---

## 2. Deferred Capabilities

- **OCR for Scanned Documents**: Lossy optical character recognition cannot currently satisfy character-exact span hashing and is deferred.
- **Graph Database Engine (Neo4j / Kùzu)**: Deferred to Milestone 3 behind the `BaseGraphStore` interface. Section hierarchy expansion is handled via document metadata and heading paths until a measured graph need exists.
- **Per-Tenant Vector Collections**: Payload-level multitenancy (`tenant_id` payload index) is the canonical architecture. Separate physical collections are not created per tenant.

---

## 3. Known Gaps & Operational Notes

- **Evaluation Coverage**: `tests/eval/` provides a deterministic golden harness (120 queries) gating recall@5, MRR@10, claim exactness, abstention precision, and latency. Recalibrating reranker/abstention thresholds against a production inference model remains an operational exercise (`0.4b` strategy lab is still open).
- **Inference Dependency**: The API requires the shared inference sidecar for embeddings/reranking; startup verification fails fast unless `VERIFY_INFERENCE_ON_STARTUP=false` or `PYTHON_ENV=test` (deterministic mocks).
- **Postgres RLS Threat Model**: RLS is forced on tenant tables and enforced for the non-owner `doc_nexus_app` role with least-privilege table grants. Trusted background workers still use the transaction-local `app.rls_system` GUC to operate across tenants, so a compromised process holding the application role credentials could set that GUC. Splitting worker credentials into a separate BYPASSRLS role/connection is the next hardening step for stricter threat models.
- **Celery Dependency**: Celery execution mode requires an external Redis broker; when absent, the system degrades safely to asyncio background execution. Celery now uses the same inference embedding service as the API.
- When new gaps or compromises are introduced, document them here immediately rather than leaving them unspoken.
