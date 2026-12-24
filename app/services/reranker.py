"""Cross-Encoder reranking service.

Invokes CrossEncoderService (ported from echo-gate) to perform cross-encoder
reranking with query-bucketing, max batch size limits, and confidence threshold
gating to enforce zero-noise abstention.
"""

from __future__ import annotations

import logging

from app.config import get_settings
from app.services.cross_encoder_service import CrossEncoderService, InferenceUnavailable
from app.services.inference_client import InferenceClient
from app.services.qdrant.base import ScoredChunkResult

logger = logging.getLogger(__name__)
settings = get_settings()


class RerankerService:
    """
    Reranks candidate chunks using a cross-encoder model via CrossEncoderService.
    """

    def __init__(
        self,
        cross_encoder: CrossEncoderService | None = None,
        client: InferenceClient | None = None,
        confidence_threshold: float | None = None,
    ) -> None:
        if cross_encoder is not None:
            self.cross_encoder = cross_encoder
        else:
            self.cross_encoder = CrossEncoderService(inference_client=client)

        self.confidence_threshold = (
            confidence_threshold
            if confidence_threshold is not None
            else settings.RERANKER_CONFIDENCE_THRESHOLD
        )

    async def rerank_candidates(
        self,
        query: str,
        candidates: list[ScoredChunkResult],
    ) -> tuple[list[ScoredChunkResult], bool, float]:
        """
        Reranks candidate chunks against query.

        Returns:
            tuple of (reranked_candidates, abstained, max_confidence)
        """
        if not candidates:
            return [], True, 0.0

        pairs = [(query, c.text) for c in candidates]

        # Use CrossEncoderService to predict pairwise scores with query grouping and batch capping
        rerank_failed = False
        try:
            scores = await self.cross_encoder.rerank_predict_async(pairs)
        except (InferenceUnavailable, Exception) as ex:
            logger.warning(
                "Cross-encoder rerank failed (%s); fail-open retaining initial retrieval scores",
                ex,
            )
            scores = [c.score for c in candidates]
            rerank_failed = True

        scored_candidates: list[ScoredChunkResult] = []
        for cand, score in zip(candidates, scores, strict=False):
            updated = ScoredChunkResult(
                chunk_id=cand.chunk_id,
                document_id=cand.document_id,
                score=round(float(score), 4),
                text=cand.text,
                start_char=cand.start_char,
                end_char=cand.end_char,
                source_sha256=cand.source_sha256,
                metadata=dict(cand.metadata or {}),
            )
            updated.metadata["rerank_score"] = updated.score
            if rerank_failed:
                updated.metadata["rerank_degraded"] = True
            scored_candidates.append(updated)

        scored_candidates.sort(key=lambda c: c.score, reverse=True)

        max_confidence = scored_candidates[0].score if scored_candidates else 0.0
        abstained = (max_confidence < self.confidence_threshold) if not rerank_failed else False

        return scored_candidates, abstained, max_confidence
