import pytest

from app.services.inference_client import MockInferenceClient
from app.services.qdrant.base import ScoredChunkResult
from app.services.reranker import RerankerService
from app.services.span_merger import SpanMerger


def test_span_merger_substring_deduplication():
    merger = SpanMerger(max_candidates=5)

    c1 = ScoredChunkResult(
        chunk_id="c1",
        document_id="doc_1",
        score=0.9,
        text="The policy requires all invoices to be submitted within 30 days of purchase.",
        metadata={},
    )
    # c2 is a substring of c1 from the same document
    c2 = ScoredChunkResult(
        chunk_id="c2",
        document_id="doc_1",
        score=0.7,
        text="invoices to be submitted within 30 days",
        metadata={},
    )
    # c3 is from another document
    c3 = ScoredChunkResult(
        chunk_id="c3",
        document_id="doc_2",
        score=0.8,
        text="Unrelated text about system uptime.",
        metadata={},
    )

    merged = merger.merge_candidates([c1, c2, c3])
    # c2 should have been merged into c1
    assert len(merged) == 2
    assert merged[0].chunk_id == "c1"
    assert merged[0].score == 0.9


def test_span_merger_overlap_stitching():
    merger = SpanMerger(max_candidates=5)

    full_text = (
        "Payment terms require all invoices to be reviewed and approved by management. "
        "Once approved, payment issues in 14 days."
    )
    split_at = full_text.index("reviewed and approved")
    chunk_head = ScoredChunkResult(
        chunk_id="head",
        document_id="doc_1",
        score=0.75,
        text=full_text[:split_at],
        start_char=0,
        end_char=split_at,
        source_sha256="sha",
        metadata={"page_number": 1},
    )
    chunk_tail = ScoredChunkResult(
        chunk_id="tail",
        document_id="doc_1",
        score=0.80,
        text=full_text[split_at:],
        start_char=split_at,
        end_char=len(full_text),
        source_sha256="sha",
        metadata={"page_number": 1},
    )

    merged = merger.merge_candidates([chunk_head, chunk_tail])
    assert len(merged) == 1
    assert merged[0].text == full_text
    assert merged[0].start_char == 0
    assert merged[0].end_char == len(full_text)
    assert merged[0].score == 0.80


def test_span_merger_does_not_stitch_non_contiguous_spans():
    merger = SpanMerger(max_candidates=5)
    first = ScoredChunkResult(
        chunk_id="a",
        document_id="doc_1",
        score=0.9,
        text="Payment terms require all invoices to be reviewed.",
        start_char=10,
        end_char=57,
        source_sha256="sha",
        metadata={"page_number": 1},
    )
    second = ScoredChunkResult(
        chunk_id="b",
        document_id="doc_1",
        score=0.8,
        text="reviewed and approved by management. Later clause.",
        start_char=200,
        end_char=251,
        source_sha256="sha",
        metadata={"page_number": 1},
    )
    merged = merger.merge_candidates([first, second])
    assert len(merged) == 2


def test_span_merger_keeps_same_text_from_different_documents():
    merger = SpanMerger(max_candidates=5)
    doc_a = ScoredChunkResult(
        chunk_id="a",
        document_id="doc_a",
        score=0.9,
        text="Identical boilerplate wording in two documents.",
        metadata={},
    )
    doc_b = ScoredChunkResult(
        chunk_id="b",
        document_id="doc_b",
        score=0.8,
        text="Identical boilerplate wording in two documents.",
        metadata={},
    )
    merged = merger.merge_candidates([doc_a, doc_b])
    assert {m.document_id for m in merged} == {"doc_a", "doc_b"}


@pytest.mark.asyncio
async def test_reranker_service_scoring_and_abstention():
    mock_client = MockInferenceClient()
    reranker = RerankerService(client=mock_client, confidence_threshold=0.4)

    high_rel = ScoredChunkResult(
        chunk_id="h1",
        document_id="doc_1",
        score=0.5,
        text="FastAPI provides high performance ASGI routing.",
        metadata={},
    )
    low_rel = ScoredChunkResult(
        chunk_id="h2",
        document_id="doc_2",
        score=0.5,
        text="A recipe for apple pie requires flour and butter.",
        metadata={},
    )

    # 1. High match query
    results, abstained, max_conf = await reranker.rerank_candidates(
        query="FastAPI ASGI routing",
        candidates=[low_rel, high_rel],
    )
    assert not abstained
    assert max_conf >= 0.4
    assert results[0].chunk_id == "h1"

    # 2. Query with zero relevant matches -> Abstention triggered
    unrelated_query = "Quantum computing superposition qubits"
    _results_abs, abstained_abs, max_conf_abs = await reranker.rerank_candidates(
        query=unrelated_query,
        candidates=[low_rel, high_rel],
    )
    assert abstained_abs
    assert max_conf_abs < 0.4
