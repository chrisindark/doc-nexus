from __future__ import annotations

import asyncio
import logging
from functools import partial

from app.schemas.query import ChunkResult, QueryFilters, QueryResponse, VerbatimClaim
from app.services.embeddings.base import BaseEmbeddingService
from app.services.qdrant import BaseCollection, DocumentChunksCollection
from app.services.reranker import RerankerService
from app.services.span_merger import SpanMerger
from app.services.verbatim_extractor import VerbatimClaimExtractor

logger = logging.getLogger(__name__)


class QueryService:
    def __init__(
        self,
        embedding_service: BaseEmbeddingService,
        document_chunks_collection: BaseCollection | None = None,
        verbatim_extractor: VerbatimClaimExtractor | None = None,
        span_merger: SpanMerger | None = None,
        reranker_service: RerankerService | None = None,
    ):
        self.embedding_service = embedding_service
        self.document_chunks_collection = (
            document_chunks_collection or DocumentChunksCollection()
        )
        self.verbatim_extractor = verbatim_extractor or VerbatimClaimExtractor(
            embedding_service=embedding_service
        )
        self.span_merger = span_merger or SpanMerger()
        self.reranker_service = reranker_service or RerankerService()

    async def query_documents(
        self,
        query: str,
        tenant_id: str,
        filters: QueryFilters | None = None,
        top_k: int = 5,
        min_confidence: float = 0.35,
        top_claims: int = 3,
    ) -> QueryResponse:
        # Extract scoped filters
        product_id = filters.product_id if filters else None
        subject = filters.subject if filters else None
        doc_ids = filters.document_ids if filters else None

        # 1. Embed query off the event loop (dense + optional sparse BM25 vector)
        query_vector, sparse_vector = await asyncio.to_thread(
            self.embedding_service.embed_query_dual, query
        )

        # 2. Strict tenant-isolated hybrid vector search (RRF server-side fusion)
        fetch_limit = max(top_k * 3, 25)
        candidate_chunks = await asyncio.to_thread(
            partial(
                self.document_chunks_collection.search,
                query_vector=query_vector,
                tenant_id=tenant_id,
                sparse_vector=sparse_vector,
                product_id=product_id,
                subject=subject,
                document_ids=doc_ids,
                limit=fetch_limit,
            )
        )

        # 3. Pre-Rerank deduplication & span interval merging
        merged_candidates = await asyncio.to_thread(
            self.span_merger.merge_candidates, candidate_chunks
        )

        # 4. Cross-Encoder reranking off the event loop
        reranked_candidates, abstained, max_confidence = (
            await self.reranker_service.rerank_candidates(
                query=query,
                candidates=merged_candidates,
            )
        )

        # Select top_k post-rerank chunks
        selected_chunks = reranked_candidates[:top_k]

        # 5. Format chunk results
        results: list[ChunkResult] = [
            ChunkResult(
                chunk_id=sc.chunk_id,
                document_id=sc.document_id,
                score=sc.score,
                text=sc.text,
                start_char=sc.start_char,
                end_char=sc.end_char,
                source_sha256=sc.source_sha256,
                metadata=sc.metadata,
            )
            for sc in selected_chunks
        ]

        # 6. Extract verbatim claims directly from top reranked chunks (if not abstained)
        claims: list[VerbatimClaim] = []
        if not abstained and results:
            claims = await asyncio.to_thread(
                partial(
                    self.verbatim_extractor.extract_claims,
                    query=query,
                    query_vector=query_vector,
                    chunks=results,
                    min_confidence=min_confidence,
                    top_claims=top_claims,
                )
            )

        return QueryResponse(
            query=query,
            tenant_id=tenant_id,
            claims=claims,
            results=results,
            total_results=len(results),
            abstained=abstained,
            confidence_score=max_confidence,
        )
