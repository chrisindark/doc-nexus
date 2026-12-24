# ADR 0004: Disposable Retrieval Strategy Lab

## Status
Accepted (2026-10-27)

## Context
Evaluating different retrieval units (coarse chunks vs. fine-grained claims) and embedding modes (dense, sparse, hybrid, context-prefixed) requires empirical measurement across real queries. Running multiple active retrieval variants in production leads to code rot and operational confusion.

## Decision
1. Isolate retrieval experimentation in an offline disposable strategy lab (`tests/eval/` and `app.eval`).
2. Manage experimental indexes in separate Qdrant collections (`doc_nexus_chunks__{variant}`).
3. Enforce a single active retrieval strategy in production (`QueryService`), with losing variants permanently deleted after measurement.
4. Measure variants against equal retrieved character budgets rather than arbitrary fixed-k counts.

## Consequences
- Prevents technical debt from temporary experiments accumulating in production code paths.
- Quantifies precision, recall@k, and latency before promoting changes.
