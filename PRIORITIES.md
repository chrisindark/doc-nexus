# doc-nexus Priorities & Active Work Queue

**Status:** Pre-1.0 MVP Hardening  
**Baseline Quality Gate:** `poetry run ruff check . && poetry run pytest -v && poetry run python scripts/check_doc_capabilities.py`  
**Rules:**
1. Work top to bottom. Implement one priority item or clearly bounded slice at a time.
2. Maintain strict non-negotiable invariants: verification before completion, zero-trust tenant isolation, verbatim claims guarantee, no generative rewriting.
3. Check `docs/limitations.md` before starting work to avoid attempting intentional boundaries.

---

## Active Priorities

### P0 — Evaluation Harness & Event-Loop Hygiene
- [x] **Retrieval Eval Harness (`tests/eval/`)**: Committed golden query set (120 queries) with Markdown fixture. Measures and asserts `recall@5`, `MRR@10`, `claim_exactness`, `expected_claim_recall`, `abstention_precision`, `max_result_chars` budget, and `p95_latency`.
- [x] **Span Verification Endpoint**: Implement `GET /api/v1/documents/{document_id}/span?start=&end=` allowing clients to independently verify returned claims against source content hash.
- [x] **Event-Loop Non-Blocking Offload**: Wrap CPU/IO-heavy parsing (`parser.parse`), embedding calls, Qdrant search/upsert, and span merging in `asyncio.to_thread` within async request/worker paths.

### P1 — Hybrid Retrieval & Ingestion Idempotency
- [x] **Native Hybrid Qdrant Retrieval**: Upgrade Qdrant points with dual vectors (dense 384 + BM25 sparse) fused with `Prefetch` and `FusionQuery(fusion=RRF)` maintaining hard `tenant_id` filters, pre-rerank span deduplication (`SpanMerger`), and cross-encoder reranking off the event loop (`RerankerService`).
- [x] **PostgreSQL with Kernel-Enforced RLS**: Ported non-owner application role and transaction-local `app.current_tenant` GUCs via `TenantContextMiddleware` and `app/core/rls.py`, enabling hardware/kernel-enforced tenant isolation. RLS is forced and grants are least-privilege.
- [x] **Document Ingestion Deduplication**: Compute sha256 checksum on ingest; detect re-ingestion of identical content for the same tenant/product/subject and return existing document without duplicating points.
- [x] **Per-Tenant Index Declaration**: Declare `tenant_id` payload index with `KeywordIndexParams(is_tenant=True)` to build tenant-specific HNSW subgraphs (with keyword fallback for older servers).

### P2 — Extended Formats & Graph Seams
- [x] **Lossless Span Chunking (`SpanChunker`)**: Ensure chunk boundaries only divide on natural syntax boundaries and never rewrite source text; emit exact source offsets.
- [ ] **BaseGraphStore Adapter**: Introduce abstract `BaseGraphStore` with `NullGraphStore` and embedded `KuzuGraphStore` / `NetworkxGraphStore` for section hierarchy traversal.

---

## Historical Record
For completed milestones, architecture decision records, and long-term plans, see [`docs/ROADMAP.md`](docs/ROADMAP.md) and [`docs/adr/`](docs/adr/).
