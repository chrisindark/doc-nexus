# ADR 0002: Defer Neo4j / Graph Database Behind BaseGraphStore Port

## Status
Accepted (2026-10-27)

## Context
While knowledge graphs can aid in entity co-occurrence and multi-hop reference traversal, introducing a JVM-based graph cluster (Neo4j) prematurely adds operational friction, GPLv3 licensing constraints, and multi-tenant isolation complexities.

## Decision
1. Defer external graph database adoption to Milestone 3.
2. Abstract all graph capabilities behind a clean `BaseGraphStore` port (`upsert_document_graph`, `neighbors(chunk_id, depth, tenant_id)`, `delete_document`).
3. Maintain a default `NullGraphStore` for Milestones 1–2 and an in-memory `NetworkxGraphStore` for testing.
4. Evaluate embedded solutions like Kùzu (embedded, MIT license, zero server footprint) before introducing a standalone Neo4j cluster.

## Consequences
- Faster MVP delivery focused strictly on verbatim extractive retrieval.
- Zero server overhead during local development and testing.
- Clean port architecture prevents vendor lock-in.
