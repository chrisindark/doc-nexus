import hashlib
import json
import math
from pathlib import Path
from time import perf_counter

import pytest
from qdrant_client import QdrantClient

from app.services.chunker import RecursiveCharacterChunker
from app.services.embeddings.inference_embedding import (
    DeterministicMockDualEmbeddingService,
)
from app.services.inference_client import MockInferenceClient
from app.services.parsers.markdown import MarkdownParser
from app.services.qdrant import DocumentChunksCollection, QdrantClientService
from app.services.query_service import QueryService
from app.services.reranker import RerankerService

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = ROOT / "tests" / "eval" / "golden.json"
FIXTURE_PATH = ROOT / "tests" / "eval" / "fixtures" / "handbook.md"
CHAR_BUDGET = 2500


@pytest.mark.asyncio
async def test_retrieval_eval_harness():
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    queries = golden["queries"]
    fixture_bytes = FIXTURE_PATH.read_bytes()
    fixture_text = fixture_bytes.decode("utf-8")
    source_sha256 = hashlib.sha256(fixture_bytes).hexdigest()
    assert len(queries) >= 100

    pages = MarkdownParser().parse(fixture_bytes, "handbook.md")
    chunks = RecursiveCharacterChunker(chunk_size=500, chunk_overlap=100).chunk_document(
        pages=pages,
        document_id="eval-doc",
        tenant_id="eval-tenant",
        product_id="eval-product",
        filename="handbook.md",
        subject="handbook",
        source_sha256=source_sha256,
    )
    assert chunks
    for chunk in chunks:
        assert fixture_text[chunk.start_char:chunk.end_char] == chunk.text

    embedder = DeterministicMockDualEmbeddingService(dimension=384)
    dense, sparse = embedder.embed_texts_dual([c.text for c in chunks])
    client = QdrantClient(":memory:")
    store = DocumentChunksCollection(
        client_service=QdrantClientService(client=client),
        collection_name="eval_collection",
        dimension=384,
    )
    store.upsert_chunks(chunks, dense, sparse_embeddings=sparse)
    reranker = RerankerService(
        client=MockInferenceClient(dimension=384),
        confidence_threshold=0.35,
    )
    query_service = QueryService(
        embedding_service=embedder,
        document_chunks_collection=store,
        reranker_service=reranker,
    )

    answerable = [q for q in queries if q["answerable"]]
    unanswerable = [q for q in queries if not q["answerable"]]
    hits = 0
    reciprocal_ranks: list[float] = []
    expected_claim_hits = 0
    total_claims = 0
    exact_claims = 0
    true_abstains = 0
    total_abstains = 0
    latencies_ms: list[float] = []
    max_result_chars = 0

    for q in queries:
        start = perf_counter()
        response = await query_service.query_documents(
            query=q["query"],
            tenant_id="eval-tenant",
            top_k=5,
            min_confidence=0.35,
            top_claims=3,
        )
        latencies_ms.append((perf_counter() - start) * 1000)

        result_chars = sum(len(r.text) for r in response.results)
        max_result_chars = max(max_result_chars, result_chars)

        if response.abstained:
            total_abstains += 1
            if not q["answerable"]:
                true_abstains += 1

        if q["answerable"]:
            expected = q["expected_span"]
            rank = next(
                (
                    i + 1
                    for i, result in enumerate(response.results)
                    if expected in result.text
                ),
                None,
            )
            if rank is not None:
                hits += 1
                reciprocal_ranks.append(1.0 / rank)
            else:
                reciprocal_ranks.append(0.0)
            if any(claim.exact_claim == expected for claim in response.claims):
                expected_claim_hits += 1

        for claim in response.claims:
            total_claims += 1
            if (
                claim.start_char is not None
                and claim.end_char is not None
                and fixture_text[claim.start_char:claim.end_char] == claim.exact_claim
                and claim.source_sha256 == source_sha256
            ):
                exact_claims += 1

    recall_at_5 = hits / len(answerable)
    mrr_at_10 = sum(reciprocal_ranks) / len(answerable)
    claim_exactness = exact_claims / total_claims if total_claims else 0.0
    expected_claim_recall = expected_claim_hits / len(answerable)
    abstention_precision = (
        true_abstains / total_abstains if total_abstains else 0.0
    )
    sorted_latencies = sorted(latencies_ms)
    p95_index = min(
        len(sorted_latencies) - 1,
        max(0, math.ceil(0.95 * len(sorted_latencies)) - 1),
    )
    p95_latency_ms = sorted_latencies[p95_index]

    metrics = {
        "queries": len(queries),
        "recall@5": round(recall_at_5, 4),
        "mrr@10": round(mrr_at_10, 4),
        "claim_exactness": round(claim_exactness, 4),
        "expected_claim_recall": round(expected_claim_recall, 4),
        "abstention_precision": round(abstention_precision, 4),
        "p95_latency_ms": round(p95_latency_ms, 2),
        "max_result_chars": max_result_chars,
    }
    print(json.dumps(metrics, indent=2))

    assert recall_at_5 >= 0.85, metrics
    assert mrr_at_10 >= 0.75, metrics
    assert total_claims > 0
    assert claim_exactness == 1.0, metrics
    assert expected_claim_recall >= 0.85, metrics
    assert unanswerable and abstention_precision >= 0.9, metrics
    assert max_result_chars <= CHAR_BUDGET, metrics
    assert p95_latency_ms < 5000, metrics
