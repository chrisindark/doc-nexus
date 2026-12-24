# doc-nexus System Architecture

`doc-nexus` is a high-performance, multi-tenant document ingestion and retrieval service built with FastAPI, Qdrant, and Sentence Transformers. It provides zero-trust tenant isolation across relational metadata and vector embeddings, backed by a **verbatim extractive Q&A guarantee**: every returned answer claim is an exact, unmutated character slice of the source document with zero LLM rewriting.

---

## 1. Architectural Principles

1. **Strict Multi-Tenancy First**: Zero-trust boundary on every read, write, vector query, and status check via `X-Tenant-ID`. Isolation is enforced directly in storage adapters, not left to client discretion.
2. **Verbatim Claims Guarantee**: No generative distortion, summarization, or paraphrasing. A claim must be a character-exact `[start_char, end_char)` slice of canonical source text, verifiable by SHA-256 through the span verification endpoint. Canonical text is the decoded UTF-8 content for TXT/Markdown; for HTML/PDF it is the parser's deterministic extracted text (identified by `extracted_text_sha256`), while `content_sha256` hashes the raw upload bytes.
3. **Tri-Store Separation of Concerns**: Each store owns exactly one responsibility:
   - **Relational SQL**: Document identity, `tenant_id`, `product_id`, `subject`, `content_sha256`, `extracted_text_sha256`, job state, file path, chunk manifest.
   - **Qdrant Vector Database**: Vector embeddings (dense + sparse), chunk text, exact `[start_char, end_char)` offsets, `source_sha256`, and filter payloads (`tenant_id`, `product_id`, `subject`, `document_id`).
   - **Graph Store (Milestone 3+)**: Document structure, section hierarchies, and cross-document links. Never duplicates chunk text or vectors.
4. **Measure Before Adding Infrastructure**: No new datastore, model, or pipeline component is adopted unless measured by the evaluation harness.

---

## 2. Ingestion & Retrieval Pipeline

```mermaid
flowchart TD
    Client(["External Client / Tenant"])

    subgraph API ["FastAPI Gateway"]
        Auth["Tenant Boundary (X-Tenant-ID)"]
        IngestCtrl["POST /api/v1/ingest"]
        StatusCtrl["GET /api/v1/status/{job_id}"]
        QueryCtrl["POST /api/v1/query"]
        DocCtrl["GET/DELETE /api/v1/documents"]
    end

    subgraph Storage ["Tri-Store Topology"]
        SQL[(SQL Database\nDocuments & IngestionJobs)]
        Qdrant[(Qdrant Vector Store\nPayload-Isolated Chunks)]
        FS[("Local File Storage\n/data/uploads/{tenant_id}/...")]
    end

    Client --> Auth
    Auth --> IngestCtrl
    Auth --> StatusCtrl
    Auth --> QueryCtrl
    Auth --> DocCtrl

    IngestCtrl --> SQL
    IngestCtrl --> FS
    IngestCtrl -->|Background Task| Worker["Ingestion Worker\n(Parser -> Chunker -> Embedder)"]
    Worker --> SQL
    Worker --> Qdrant

    QueryCtrl -->|Tenant-Filtered Query| Qdrant
    Qdrant -->|Candidate Chunks| Extractor["Verbatim Claim Extractor"]
    Extractor -->|Verbatim Spans| Client
```

---

## 3. Store Contracts & Invariants

| Store | Owns | Never Stores | Join Key |
|---|---|---|---|
| **SQL** | Document metadata, `tenant_id`, `product_id`, `subject`, `content_sha256`, `extracted_text_sha256`, job state, file paths | Dense vectors, full text payload | `document_id`, `job_id` |
| **Qdrant** | Chunk text, exact char offsets, `source_sha256`, dense (384-dim) & sparse vectors, payload filters (`tenant_id`, `product_id`, `subject`, `document_id`) | Ingestion job lifecycle, relational joins | `chunk_id` (point ID) |
| **Graph** *(M3)* | Section hierarchy (`Document → Section → Chunk`) and links | Chunk text, raw vectors, ACL tokens | `tenant_id` + `chunk_id` |

### Key System Invariants
- `chunk.text == canonical_text[start_char:end_char]`: Parsers and the chunker emit exact slices without rewriting or re-spacing text. `SpanMerger` only deduplicates within a document and only merges spans when offsets and section metadata prove exact contiguity.
- **Claim Provenance**: Every `VerbatimClaim` includes `start_char`, `end_char`, and `source_sha256`; `GET /api/v1/documents/{document_id}/span` re-extracts canonical text, verifies its hash, and returns a span hash for independent client verification.
- **Cascading Deletion**: Document deletion deletes tenant-scoped Qdrant points first (aborting on vector errors), then removes database records and physical upload files.
- **Zero Cross-Tenant Leakage**: Every Qdrant search must specify a `FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))` filter.
