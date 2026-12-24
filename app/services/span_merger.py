"""Pre-rerank deduplication and span-safe merging for candidate chunks.

Only chunks from the same document are deduplicated. Merging is restricted to
exactly contiguous spans with matching offsets/section metadata so the resulting
text remains an exact source slice.
"""

from __future__ import annotations

import re

from app.services.qdrant.base import ScoredChunkResult


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _jaccard_similarity(set_a: set[str], set_b: set[str]) -> float:
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a.intersection(set_b))
    union = len(set_a.union(set_b))
    return intersection / union if union > 0 else 0.0


def _section_key(metadata: dict) -> tuple:
    inner = metadata.get("metadata") if isinstance(metadata.get("metadata"), dict) else {}
    return (
        metadata.get("page_number"),
        metadata.get("section_heading") or inner.get("section_heading"),
        tuple(metadata.get("heading_path") or inner.get("heading_path") or []),
    )


class SpanMerger:
    """
    Deduplicates/merges candidate chunks within the same document without ever
    synthesizing non-contiguous text.
    """

    def __init__(
        self,
        max_candidates: int = 50,
        similarity_threshold: float = 0.85,
    ) -> None:
        self.max_candidates = max_candidates
        self.similarity_threshold = similarity_threshold

    def merge_candidates(
        self,
        candidates: list[ScoredChunkResult],
    ) -> list[ScoredChunkResult]:
        if not candidates:
            return []

        sorted_candidates = sorted(candidates, key=lambda c: c.score, reverse=True)
        merged: list[ScoredChunkResult] = []
        token_cache: dict[str, set[str]] = {}

        for candidate in sorted_candidates:
            matched_idx = -1
            cand_tokens = token_cache.setdefault(candidate.text, _tokenize(candidate.text))

            for idx, existing in enumerate(merged):
                if candidate.document_id != existing.document_id:
                    continue

                if candidate.text in existing.text:
                    existing.score = max(existing.score, candidate.score)
                    matched_idx = idx
                    break
                if existing.text in candidate.text:
                    candidate.score = max(existing.score, candidate.score)
                    merged[idx] = candidate
                    matched_idx = idx
                    break

                span_merged = self._merge_contiguous(existing, candidate)
                if span_merged is not None:
                    merged[idx] = span_merged
                    matched_idx = idx
                    break

                if _section_key(candidate.metadata or {}) != _section_key(existing.metadata or {}):
                    continue
                existing_tokens = token_cache.setdefault(
                    existing.text, _tokenize(existing.text)
                )
                if (
                    _jaccard_similarity(cand_tokens, existing_tokens)
                    >= self.similarity_threshold
                ):
                    existing.score = max(existing.score, candidate.score)
                    matched_idx = idx
                    break

            if matched_idx == -1:
                merged.append(candidate)

        merged.sort(key=lambda c: c.score, reverse=True)
        return merged[: self.max_candidates]

    @staticmethod
    def _merge_contiguous(
        first: ScoredChunkResult,
        second: ScoredChunkResult,
    ) -> ScoredChunkResult | None:
        """Merge only when offsets and section metadata prove exact adjacency."""
        if (
            first.start_char is None
            or first.end_char is None
            or second.start_char is None
            or second.end_char is None
        ):
            return None
        if _section_key(first.metadata or {}) != _section_key(second.metadata or {}):
            return None
        if first.source_sha256 != second.source_sha256:
            return None

        if first.end_char == second.start_char:
            merged_text = first.text + second.text
            start_char, end_char = first.start_char, second.end_char
            base = first if first.score >= second.score else second
        elif second.end_char == first.start_char:
            merged_text = second.text + first.text
            start_char, end_char = second.start_char, first.end_char
            base = first if first.score >= second.score else second
        else:
            return None

        if len(merged_text) != end_char - start_char:
            return None
        metadata = dict(base.metadata or {})
        metadata["merged_contiguous_spans"] = True
        return ScoredChunkResult(
            chunk_id=base.chunk_id,
            document_id=base.document_id,
            score=max(first.score, second.score),
            text=merged_text,
            start_char=start_char,
            end_char=end_char,
            source_sha256=base.source_sha256,
            metadata=metadata,
        )
