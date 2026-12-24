# ADR 0005: Document Versioning, Format-Safe Cutover, and Scale-Safe Multi-Doc Retrieval

## Status
Proposed (2026-12-24)

## Context
Customers upload collections of business documents (e.g., banking account types, minimum balances, debit card privileges, fee schedules) that evolve over time and across file formats—same-format updates (Markdown → Markdown, PDF → PDF) as well as cross-format replacements (PDF → TXT). At the same time, a tenant's corpus can grow from dozens to 10,000+ documents queried by end-user chatbots.

`doc-nexus` needs a design that:
1. Retires superseded documents cleanly and deletes them from hot indexes (Qdrant and the future `BaseGraphStore`) via a deferred cron job.
2. Prevents downtime, empty results, or mixed old/new claims during document replacement—including when a new upload fails to parse (e.g., scanned PDF without OCR).
3. Scales multi-document chatbot retrieval without blowing up latency or returning ambiguous mashups from different products/accounts.
4. Preserves core invariants: strict `X-Tenant-ID` isolation, SQL as source of truth in the tri-store model, stateless queries, and verbatim extractive guarantees (`original[start:end]`).

## Decision

### 1. Document Lineage & Lifecycle Schema (SQL as Source of Truth)
Because SQL, Qdrant, and a graph database do not share a single ACID transaction, async SQL owns authoritative document lifecycle state. Extend `Document` (`app/db/models.py`) with:
- **Lineage:** `logical_key` (scoped to `(tenant_id, product_id)`), `version` (monotonic per `logical_key`), `supersedes_id` (FK to prior `documents.id`).
- **State machine:** `status` (`staging`, `active`, `superseded`, `failed`, `purged`), `activated_at`, `superseded_at`, `purge_after`, `purged_at`.
- **Format & dedup metadata (per version row):** `source_format` (`markdown` | `pdf` | `text` | `html`), `parser_version`, `file_sha256` (exact binary duplicate check), `content_sha256` (normalized extracted-text hash), and `extracted_char_count`.
- **Optional effective dating:** `effective_from` / `effective_until` for policies uploaded ahead of their active date.

Rules:
- `logical_key` must be **extension- and MIME-agnostic**. Never derive it from the full filename (`policy.pdf` vs. `policy.txt` would otherwise both stay live and contradict each other).
- Do not silently auto-supersede based on semantic similarity; similarity may only be used to suggest a replacement for explicit caller confirmation.
- Use `content_sha256` alongside `file_sha256`: re-exported PDFs and cross-format exports of identical text always differ in raw bytes.

```mermaid
stateDiagram-v2
    [*] --> staging : Upload v2 (parse, chunk, embed)
    staging --> failed : Parse/embed/gate error (v1 stays live)
    staging --> active : Atomic SQL cutover + flag flip
    active --> superseded : Replaced by v3 (set purge_after)
    superseded --> active : Rollback within grace window
    superseded --> purged : Cron deletes Qdrant + Graph artifacts
    failed --> purged : Cron cleans orphaned staging data
```

### 2. Blue/Green Cutover & Format-Safe Promotion Gates
1. **Stage v2 invisibly:** Parse, chunk, embed, and upsert all v2 chunks to Qdrant with `document_id = v2.id` and `is_active = false` (`wait=True`). Write v2 graph artifacts (once Milestone 3 lands) tagged with `(tenant_id, document_id)`.
2. **Gate promotion before touching v1:**
   - Require `chunks_created > 0`, `extracted_char_count > 0`, and no `empty_document` parser warning. This is critical for PDFs because OCR is deferred and `PDFParser` returns an empty page warning rather than raising on scanned files.
   - Optionally flag suspicious shrinkage using **extracted character/word count**—never raw `file_size`, which drops drastically on valid conversions like PDF → TXT—unless overridden (`force_replace=true`).
3. **Atomic SQL cutover:** In one SQL transaction, mark `v2.status = 'active'` (`activated_at = now()`) and `v1.status = 'superseded'` (`superseded_at = now()`, `purge_after = now() + grace_period`).
4. **Update Qdrant payload flags immediately (no waiting for cron):**
   - Add an indexed boolean payload field `is_active` on the Qdrant chunks collection.
   - Call `set_payload` to flip `is_active = true` on `v2` **first**, then `is_active = false` on `v1`, preventing a momentary empty-results gap.
   - For strict zero-stale compliance during the brief two-call transition window, post-validate the top ~25 returned `document_id`s against SQL rather than sending a large active-ID list into Qdrant.
5. **Normalize citation semantics across formats:** Keep format-specific fields (`heading_path`, `section_heading`, `start_line`/`end_line`, `total_pages`) optional and expose `source_format` on chunks/results because `page_number` means section index in `MarkdownParser`, physical page in `PDFParser`, and is always `1` in `TextParser`.

| Aspect | Markdown → Markdown | PDF → PDF | PDF → TXT (Mixed) |
| :--- | :--- | :--- | :--- |
| **Cutover & purge** | Same (`document_id` + SQL state) | Same | Same |
| **Lineage key** | `logical_key` | `logical_key` | Must ignore extension & MIME type |
| **Promotion gate** | `chunks > 0` | Reject `empty_document` (no OCR) | Reject `empty_document`; compare extracted chars, not `file_size` |
| **Dedup hash** | Raw hash usually sufficient | `file_sha256` + `content_sha256` | `content_sha256` required (raw hash always differs) |
| **Section diffing** | Possible via heading slugs | Unreliable (page shifts) | Not possible (flat text) |
| **Graph anchors** | Heading slugs survive edits | Page numbers shift | Old `page=N` links break; anchor cross-doc links to `logical_key` |
| **Citation meaning** | `page_number` = section index | `page_number` = physical page | `page_number` = always `1` (use char offsets) |

### 3. Graph Store Compatibility (`BaseGraphStore`, Future Milestone 3)
- Tag every document-version subgraph and owned edge with `(tenant_id, document_id)`.
- Keep shared entity nodes separate from version-owned assertion edges (e.g., `(DocumentVersion)-[:DEFINES {chunk_id}]->(Entity)`) so purging v1 never deletes entities still referenced by v2 or other documents.
- Attach durable cross-document links to `logical_key` rather than format-specific anchors (e.g., `page=4`), marking old anchors for re-linking on format changes or heading renames.

### 4. Deferred Cron Purge (Hot Index GC vs. Cold Audit Archive)
- Implement purge as a standalone, idempotent async service function so it can run on Celery Beat (when Redis is present) or via OS cron/CLI without Celery.
- Run under `system_rls_context()` to discover expired rows across tenants, passing explicit `(doc.id, doc.tenant_id)` to every downstream store delete.
- Target both:
  - `status = 'superseded' AND purge_after <= now() AND purged_at IS NULL`
  - Stale `status IN ('staging', 'failed')` records older than a configured TTL (cleans orphaned vectors from crashed ingests).
- Execution order:
  1. Qdrant: `delete_by_document(doc.id, doc.tenant_id)`.
  2. Graph store: `delete_document(doc.id, doc.tenant_id)` (once implemented).
  3. Record `status = 'purged'` and `purged_at = now()`.
- **Raw file retention:** Removing v1 from Qdrant and the graph keeps hot retrieval clean and fast. Hard-deleting the raw file and SQL row should be configurable separately from hot-index purge, because banking/compliance audits and verification of previously returned verbatim spans still require the original source bytes.

### 5. Scale-Safe Multi-Document Retrieval & Chatbot Disambiguation
- **Single-pass hybrid search as default:** Do not loop over documents or require an LLM document-router before searching (routers miss buried exceptions). Query all eligible tenant chunks in one Qdrant RRF request filtered by `tenant_id` (`KeywordIndexParams(is_tenant=True)`, per ADR 0001) + `is_active == true` + any caller-known `product_id` / `subject` filters.
- **Keep compute `O(1)` in corpus size:** Rely on bounded `fetch_limit`, `SpanMerger` (`max_candidates = 15`), and `RerankerService` so cross-encoder reranking and `VerbatimClaimExtractor` cost the same at 10,000 docs/tenant as at 10 docs/tenant.
- **Never pass thousands of `document_id`s in query filters:** At 1,000–10,000 docs/tenant, filter using Qdrant's indexed `is_active == true` boolean; reserve SQL checks strictly for post-validating the top candidate IDs.
- **Per-document diversity & quantization at scale:** Guard against one huge document crowding out smaller docs via per-document chunk caps before reranking (or Qdrant `query_points_groups`). Enable Qdrant scalar/binary quantization with reranker rescoring when total vectors reach multi-million scale.
- **Disambiguation contract (upstream chatbot layer):** Group top reranked chunks/claims by `(document_id, product_id, subject)`:
  - *Clear winner:* return direct verbatim claim(s) and citation.
  - *Close tie across multiple docs/products:* present grouped options/clarifying choices (e.g., Savings vs. Current vs. Salary minimum balance) rather than merging incompatible claims.
  - *Low confidence (`abstained = true`):* abstain clearly and offer rephrasing or escalation.
  - Keep multi-turn selection state in the chatbot client, preserving `doc-nexus`'s stateless query lifecycle.

## Consequences
- **Zero-downtime updates:** Active queries stay healthy even if a new upload is malformed, scanned, or takes minutes to embed; rollback is instant during the grace period.
- **Format flexibility:** Markdown, PDF, TXT, and HTML can replace one another seamlessly under one `logical_key` without silent corruption or broken filters.
- **Predictable latency at scale:** Hybrid search with `is_tenant=True` + `is_active=true` plus bounded reranking stays responsive from 100 to 10,000+ docs per tenant.
- **Added schema & operational surface:** Requires an Alembic migration for lifecycle columns, Qdrant `is_active` payload index + `set_payload` helper, a scheduled purge worker, and per-document diversity logic when enabled.

## Open Questions (To Finalize Before Implementation)
1. Default grace period (`purge_after`) before cron deletes superseded vectors/graph nodes (e.g., 24h vs. 7 days).
2. Raw file retention policy after hot-index purge: cold archive vs. hard delete on disk.
3. Exact threshold for suspicious extracted-text shrinkage on cutover (e.g., >50% drop).
4. Score-gap / grouping heuristic for chatbot disambiguation (direct answer vs. multiple options).
5. Whether `effective_from` / `effective_until` scheduling belongs in v1 of this feature or a follow-up slice.
