# doc-nexus API Reference

All API routes require tenant identification headers and are mounted under `/api/v1` (configured via `API_V1_PREFIX`).

---

## 1. Request Headers

| Header | Required | Description |
|---|---|---|
| `X-Tenant-ID` | **Yes** | Mandatory tenant identifier (slug: 1–128 letters, digits, `.`, `_`, `-`). Missing/empty/malformed returns `400 Bad Request`. |
| `X-Product-ID` | No | Sub-scoping product identifier (same validation rules). Can also be supplied in query bodies or form data. |
| `X-Correlation-ID` | No | Distributed tracing correlation ID. If omitted, the server generates a UUIDv4 and echoes it in the response header. |

---

## 2. Ingestion Endpoints

### Ingest Document
`POST /api/v1/ingest`
- **Status**: `202 Accepted`
- **Content-Type**: `multipart/form-data`

**Parameters**:
- `file`: `UploadFile` (Required) — Supported formats: `.pdf`, `.html`, `.md`, `.txt`, `.csv`, `.json`. Maximum size is `MAX_UPLOAD_SIZE_BYTES` (`413` when exceeded). Filenames are sanitized to a basename and stored under a server-generated name.
- `product_id`: `str` (Optional, required in form or `X-Product-ID` header).
- `subject`: `str` (Optional) — Classification tag (e.g. `billing`, `api-docs`).
- `metadata`: `str` (Optional) — JSON string of custom key-value attributes.
- `trigger_type`: `str` (Optional, default `background`) — Execution mode: `background` | `async` | `celery`.

**Response (202 Accepted)**:
```json
{
  "job_id": "c1f75960-934c-47ea-a2b1-5dfd35e18239",
  "status": "pending",
  "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
  "tenant_id": "tenant_123",
  "product_id": "prod_crm",
  "filename": "payment_terms.md",
  "created_at": "2026-10-07T12:00:00Z"
}
```

---

### Check Ingestion Job Status
`GET /api/v1/status/{job_id}`
- **Status**: `200 OK`

**Response (200 OK)**:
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
*Job status progression: `pending` → `processing` → `completed` | `failed`.*

---

## 3. Query Endpoints

### Query Documents
`POST /api/v1/query`
- **Status**: `200 OK`
- **Content-Type**: `application/json`

**Request Body**:
```json
{
  "query": "What is the refund window for annual licenses?",
  "top_k": 5,
  "filters": {
    "product_id": "prod_crm",
    "subject": "billing"
  }
}
```

**Response (200 OK)**:
```json
{
  "query": "What is the refund window for annual licenses?",
  "tenant_id": "tenant_123",
  "claims": [
    {
      "exact_claim": "Refund requests submitted within 30 days are processed automatically.",
      "confidence_score": 0.892,
      "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
      "chunk_id": "7878d654-e699-4d64-be2f-2c6386ea880a",
      "filename": "payment_terms.md",
      "section_heading": "Refund Policy",
      "heading_path": ["Policies", "Refund Policy"],
      "surrounding_context": "Refund requests submitted within 30 days are processed automatically.",
      "start_char": 41,
      "end_char": 110,
      "source_sha256": "e3b0c442…"
    }
  ],
  "results": [
    {
      "chunk_id": "7878d654-e699-4d64-be2f-2c6386ea880a",
      "document_id": "8f8045e7-a9a7-47b2-a42e-ec5f2ca0ea90",
      "score": 0.892,
      "text": "Refund requests submitted within 30 days are processed automatically...",
      "start_char": 41,
      "end_char": 174,
      "source_sha256": "e3b0c442…",
      "metadata": {
        "tenant_id": "tenant_123",
        "product_id": "prod_crm",
        "subject": "billing",
        "filename": "payment_terms.md"
      }
    }
  ],
  "total_results": 1,
  "abstained": false,
  "confidence_score": 0.892
}
```
*`results[].score` is the cross-encoder rerank score when reranking succeeds (raw `score_raw` or fallback `score`), otherwise the retrieval score. Claims are exact `[start_char, end_char)` slices of the canonical source text; see the span verification endpoint.*

`503 Service Unavailable` is returned when the inference sidecar is unreachable.

---

## 4. Document Lifecycle Endpoints

### List Documents
`GET /api/v1/documents`
- **Query Parameters**: `offset` (default 0), `limit` (default 50, max 100), `subject` (optional), `product_id` (optional; falls back to `X-Product-ID`).
- Returns `{tenant_id, documents, total}` scoped to caller's `tenant_id`.

### Get Document Details
`GET /api/v1/documents/{document_id}`
- Returns document metadata, file size, chunk count, and `content_sha256` / `extracted_text_sha256`.

### Verify Source Span
`GET /api/v1/documents/{document_id}/span?start={start}&end={end}&expected_sha256={hash}`
- **Query Parameters**: `start` (inclusive, `>=0`), `end` (exclusive, `>start`), optional `expected_sha256`.
- Returns:
  ```json
  {
    "document_id": "…",
    "tenant_id": "tenant_123",
    "start_char": 41,
    "end_char": 110,
    "text": "Refund requests submitted within 30 days are processed automatically.",
    "span_sha256": "…",
    "source_sha256": "…",
    "extracted_text_sha256": "…",
    "verified": true
  }
  ```
- `verified` is `true`/`false` when `expected_sha256` is supplied and `null` otherwise.
- Returns `400` for invalid ranges/lengths, `404` for another tenant's document, and `409` if the stored source file or extracted-text hash is inconsistent.
- Offsets are relative to canonical source text: decoded UTF-8 content for TXT/Markdown, deterministic extracted text for HTML/PDF (identified by `extracted_text_sha256`).

### Delete Document
`DELETE /api/v1/documents/{document_id}`
- **Status**: `204 No Content`
- Deletes Qdrant points first (failure aborts deletion), then drops the database record (cascading jobs), and removes the stored file.

---

## 5. System Endpoints

| Method | Path | Status | Description |
|---|---|---|---|
| `GET` | `/` | `200 OK` | App name verification banner |
| `GET` | `/health` | `200 OK` | Service health status and version |
