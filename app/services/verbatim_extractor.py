import re
from typing import Any

from app.schemas.query import ChunkResult, VerbatimClaim
from app.services.embeddings.base import BaseEmbeddingService

_STOPWORDS = {
    "what", "is", "the", "for", "in", "to", "of", "and", "a", "an", "are", "on",
    "with", "at", "by", "from", "how", "why", "when", "where", "which", "who",
    "does", "do", "can", "could", "should", "would", "that", "this", "these", "those"
}


class VerbatimClaimExtractor:
    """
    Extracts verbatim claims directly from source document chunks without any
    generative alterations or LLM hallucination.
    """

    def __init__(self, embedding_service: BaseEmbeddingService):
        self.embedding_service = embedding_service

    def extract_claims(
        self,
        query: str,
        query_vector: list[float],
        chunks: list[ChunkResult],
        min_confidence: float = 0.35,
        top_claims: int = 3,
    ) -> list[VerbatimClaim]:
        """
        Processes candidate chunks, segments them into verbatim statements,
        and scores each statement against the query.
        """
        if not chunks:
            return []

        candidates: list[dict[str, Any]] = []

        for chunk in chunks:
            raw_text = chunk.text
            statements = self._segment_statements(raw_text)

            meta = chunk.metadata or {}
            inner_meta = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
            heading_path = meta.get("heading_path") or inner_meta.get("heading_path") or []
            section_heading = meta.get("section_heading") or inner_meta.get("section_heading")
            filename = meta.get("filename") or inner_meta.get("filename") or ""

            for stmt, start_idx, end_idx in statements:
                # Capture surrounding context window from the chunk
                ctx_start = max(0, start_idx - 80)
                ctx_end = min(len(raw_text), end_idx + 80)
                context = raw_text[ctx_start:ctx_end].strip()

                abs_start = (
                    chunk.start_char + start_idx
                    if chunk.start_char is not None
                    else None
                )
                abs_end = (
                    chunk.start_char + end_idx
                    if chunk.start_char is not None
                    else None
                )

                candidates.append({
                    "exact_claim": stmt,
                    "document_id": chunk.document_id,
                    "chunk_id": chunk.chunk_id,
                    "filename": filename,
                    "section_heading": section_heading,
                    "heading_path": heading_path,
                    "surrounding_context": context,
                    "start_char": abs_start,
                    "end_char": abs_end,
                    "source_sha256": chunk.source_sha256,
                })

        if not candidates:
            return []

        # Deduplicate identical sentences across chunks
        unique_map: dict[str, dict[str, Any]] = {}
        for c in candidates:
            normalized_key = c["exact_claim"].strip().lower()
            if normalized_key not in unique_map:
                unique_map[normalized_key] = c

        unique_candidates = list(unique_map.values())
        candidate_texts = [c["exact_claim"] for c in unique_candidates]

        # 1. Semantic embeddings
        candidate_vectors = self.embedding_service.embed_texts(candidate_texts)

        # 2. Lexical analysis tokens
        query_tokens = set(re.findall(r"\w+", query.lower()))
        meaningful_tokens = {w for w in query_tokens if w not in _STOPWORDS} or query_tokens

        scored_claims: list[VerbatimClaim] = []

        for candidate, vec in zip(unique_candidates, candidate_vectors, strict=False):
            # Cosine similarity (both query_vector and vec are unit-normalized)
            cos_sim = sum(a * b for a, b in zip(query_vector, vec, strict=False))
            semantic_score = max(0.0, min(1.0, cos_sim))

            # Lexical overlap
            stmt_tokens = set(re.findall(r"\w+", candidate["exact_claim"].lower()))
            if meaningful_tokens:
                overlap = len(meaningful_tokens.intersection(stmt_tokens))
                lexical_score = overlap / len(meaningful_tokens)
            else:
                lexical_score = 0.0

            # Combined score: weighted blend of semantic + lexical
            confidence = round(0.5 * semantic_score + 0.5 * lexical_score, 4)

            if confidence >= min_confidence:
                scored_claims.append(
                    VerbatimClaim(
                        exact_claim=candidate["exact_claim"],
                        document_id=candidate["document_id"],
                        chunk_id=candidate["chunk_id"],
                        filename=candidate["filename"],
                        section_heading=candidate["section_heading"],
                        heading_path=candidate["heading_path"],
                        confidence_score=confidence,
                        surrounding_context=candidate["surrounding_context"],
                        start_char=candidate["start_char"],
                        end_char=candidate["end_char"],
                        source_sha256=candidate["source_sha256"],
                    )
                )

        # Sort claims descending by confidence score
        scored_claims.sort(key=lambda x: x.confidence_score, reverse=True)
        return scored_claims[:top_claims]

    def _segment_statements(self, text: str) -> list[tuple[str, int, int]]:
        """
        Splits chunk text into sentences and list items, returning (statement, start_idx, end_idx)
        where text[start_idx:end_idx] is guaranteed to be the exact substring.
        """
        statements: list[tuple[str, int, int]] = []
        # Pattern matching sentence terminators (. ! ?) followed by whitespace, or newlines
        delimiters = [m.start() for m in re.finditer(r"(?<=[.!?])\s+|\n+", text)]
        indices = [0, *delimiters, len(text)]

        for i in range(len(indices) - 1):
            start = indices[i]
            end = indices[i + 1]
            raw_segment = text[start:end]

            # Find exact trimmed bounds
            stripped = raw_segment.strip()
            if not stripped or len(stripped) < 8:
                continue

            # Strip markdown list markers or headings if at the start
            clean_stmt = stripped
            if re.match(r"^#{1,6}\s+", clean_stmt):
                # If it's just a heading title alone, skip unless it's a substantive sentence
                clean_stmt = re.sub(r"^#{1,6}\s+", "", clean_stmt).strip()
            if re.match(r"^[-*•]\s+", clean_stmt):
                clean_stmt = re.sub(r"^[-*•]\s+", "", clean_stmt).strip()

            if len(clean_stmt) < 8:
                continue

            # Compute relative offset in original text
            offset = raw_segment.find(clean_stmt)
            if offset != -1:
                stmt_start = start + offset
                stmt_end = stmt_start + len(clean_stmt)
                statements.append((clean_stmt, stmt_start, stmt_end))
            else:
                fallback_offset = max(0, raw_segment.find(stripped))
                statements.append(
                    (stripped, start + fallback_offset, start + fallback_offset + len(stripped))
                )

        return statements
