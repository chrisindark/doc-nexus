# ADR 0001: Keep Qdrant as Core Vector Store with Native Hybrid Retrieval

## Status
Accepted (2026-10-27)

## Context
doc-nexus requires high-performance vector search with strict multi-tenant payload isolation, fast local testing, and hybrid dense + sparse retrieval capabilities.

## Decision
1. Retain Qdrant as the sole vector store. Do not introduce alternative vector engines.
2. Utilize native hybrid retrieval using Qdrant client's `Prefetch`, `FusionQuery` (Reciprocal Rank Fusion / RRF), `SparseVectorParams`, and `Modifier.IDF` for single round-trip dense + lexical search.
3. Configure `tenant_id` payload indexes with `KeywordIndexParams(is_tenant=True)` to build per-tenant HNSW subgraphs.
4. Support both embedded in-memory mode for CI/testing and remote clusters for production deployment.

## Consequences
- Single vector storage technology across local dev and production.
- Zero extra network round-trips for hybrid fusion.
- No second vector store maintenance overhead.
