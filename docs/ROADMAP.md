# doc-nexus Product & Milestone Roadmap

`doc-nexus` is a multi-tenant document ingestion, knowledge graph, and retrieval engine. It provides strict tenant isolation across relational metadata, vector embeddings, and knowledge graphs, with a strict **verbatim extractive Q&A guarantee**: every returned answer is a set of spans that match source text character-for-character, with zero LLM rewriting.

For foundational architectural principles, store contracts, and component topology, see [`ARCHITECTURE.md`](ARCHITECTURE.md). For architectural decisions, see [`adr/`](adr/). For intentional boundaries, see [`limitations.md`](limitations.md).

---

## Strategic Principles & Non-Goals

1. **Strict Multi-Tenancy First**: Zero-trust boundary on every read, write, vector query, and graph traversal via `X-Tenant-ID`.
2. **Verbatim Claims Guarantee**: No generative distortion, summarization, or paraphrasing. A claim must be a `[start_char, end_char)` slice of the stored original.
3. **Tri-Store Separation**: SQL owns document metadata and jobs; Qdrant owns vectors and text payloads; Graph owns section hierarchy and relations.
4. **Measure Before Adding Infrastructure**: No new datastore or model is adopted unless the eval harness shows it moves recall@k, MRR, or claim exactness.

*For complete non-goals and anti-hallucination boundaries, see [`limitations.md`](limitations.md).*

---

## Milestone Dependency Graph

```mermaid
flowchart TD
    M0["Milestone 0: Baseline & Hygiene\n(Clean ruff, Alembic baseline, eval harness)"]
    M1["Milestone 1: Markdown Verbatim MVP\n(Lossless spans, Qdrant hybrid RRF, claim extractor)"]
    M2["Milestone 2: Multi-Format Ingestion\n(PDF structure, HTML boilerplate cleanup)"]
    M3["Milestone 3: Graph Layer\n(BaseGraphStore, section hierarchy, cross-doc links)"]
    M4["Milestone 4: Reranking & Verification\n(Cross-encoder reranking, abstention calibration)"]
    M5["Milestone 5: Enterprise Scale\n(Tenant quotas, multi-region replication, audit logs)"]

    M0 --> M1
    M1 --> M2
    M1 --> M3
    M1 --> M4
    M3 --> M5
    M4 --> M5
```

---

## Milestones & Definition of Done

Each milestone's DoD is mandatory: a checkbox is "done" only when its tests exist and pass in CI.

### Milestone 0: Baseline Restoration, Hygiene, and Measurement

*Objective: get to green, and make "is retrieval getting better?" answerable before changing retrieval.*

- [x] **0.1 Restore API Routers & Dependencies**
  - Re-enable `get_ingest_service` / `get_query_service` in `app/api/dependencies.py`.
  - Wire controllers in `app/main.py`.
- [x] **0.2 Code Quality & Linting**
  - Fix lint errors; achieve 0 errors on `poetry run ruff check .`.
- [x] **0.3 Database Migrations (Alembic)**
  - Baseline revision `8bc0d40a1d64_create_initial_tables.py` in `alembic/versions/`.
- [x] **0.4 Retrieval Eval Harness (gating)**
  - `tests/eval/` with committed golden set (120 queries, Markdown fixture).
  - Asserts `recall@5`, `MRR@10`, `claim_exactness`, `expected_claim_recall`, `abstention_precision`, `max_result_chars` budget, and `p95_latency`.
- [ ] **0.4b Retrieval Strategy Matrix (lab)** — implements ADR-004
  - Benchmark `chunk_struct`, `chunk_random` (control), `claim`, and `claim_ctx` across fixed character budgets.
- [x] **0.5 Event-Loop Hygiene Audit**
  - Offload blocking CPU/IO operations (file reading, parsing, embedding, Qdrant IO, span merging) using `asyncio.to_thread`.

---

### Milestone 1 (Target MVP): Markdown Verbatim Retrieval

*Objective: end-to-end ingestion and query for `.md` only, returning span-verifiable claims, with hybrid retrieval and measured abstention.*

- [x] **1.1 Structure-Aware Markdown Parser**
  - Parse headers, preserve hierarchy, and structure documents without mutating body text.
- [x] **1.2 Span-Preserving Chunker**
  - Emit character offsets into the source document without modifying boundaries.
- [x] **1.3 Hybrid Retrieval in Qdrant (dense + sparse, RRF)**
  - Dual vector configuration: dense (384) + sparse (BM25) fused via server-side Reciprocal Rank Fusion.
- [x] **1.4 Verbatim Claim Extractor**
  - Deterministic sentence/statement extraction matching exact source substrings.
- [x] **1.5 Query API Contract for Verbatim Answers**
  - Return structured claims alongside traditional chunk results.
- [x] **1.6 Document Lifecycle & Cascade Delete**
  - CRUD operations (`GET /documents`, `DELETE /documents/{id}`) with synchronized Qdrant point deletion.

---

### Milestone 2: Multi-Format Ingestion

*Objective: expand beyond Markdown to PDF, HTML, and text while maintaining span provenance.*

- [ ] **2.1 Structured PDF Ingestion**: Block detection, tables, page coordinate mapping.
- [ ] **2.2 High-Fidelity HTML Ingestion**: Noise reduction, article extraction, semantic heading tagging.

---

### Milestone 3: Graph Layer & Reference Following

*Objective: connect documents, sections, and cross-references via `BaseGraphStore`.*

- [ ] **3.1 Graph Storage Port & Adapter**: Interface with `NullGraphStore` and embedded `KuzuGraphStore` / `NetworkxGraphStore`.
- [ ] **3.2 Section Hierarchy Traversal**: Expand candidate answers to sibling context.
- [ ] **3.3 Cross-Document Reference Expansion**: Traverse markdown links (`[doc](./file.md)`).

---

### Milestone 4: Grounding Verification & Reranking

*Objective: precision filtering and reranking.*

- [ ] **4.1 Cross-Encoder Candidate Reranker**: Lightweight cross-encoder scoring on top-K retrieval candidates.
- [ ] **4.2 Calibrated Abstention**: Reject unanswerable queries cleanly with machine-readable reasons.

---

### Milestone 5: Enterprise Multi-Tenancy & Scale

*Objective: enterprise production readiness.*

- [ ] **5.1 Per-Tenant Usage & Rate Limiting**.
- [ ] **5.2 Reconciler for Async Storage Operations**.
- [ ] **5.3 Export & Audit Compliance Trails**.
