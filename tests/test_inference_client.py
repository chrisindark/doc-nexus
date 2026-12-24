import pytest

from app.services.embeddings.inference_embedding import (
    DeterministicMockDualEmbeddingService,
    InferenceEmbeddingService,
)
from app.services.inference_client import (
    DualEmbeddingResult,
    InferenceClient,
    InferenceRequestError,
    InferenceUnavailable,
    MockInferenceClient,
    SparseVector,
)


def test_mock_inference_client_dense_and_sparse():
    client = MockInferenceClient(dimension=384)
    texts = ["Hello world", "FastAPI and Qdrant integration"]
    res = client.embed_sync(texts, dense=True, sparse=True)

    assert isinstance(res, DualEmbeddingResult)
    assert len(res.dense) == 2
    assert len(res.dense[0]) == 384
    assert res.sparse is not None
    assert len(res.sparse) == 2
    assert isinstance(res.sparse[0], SparseVector)
    assert len(res.sparse[0].indices) == len(res.sparse[0].values)
    assert len(res.sparse[0].indices) > 0


def test_mock_inference_client_rerank():
    client = MockInferenceClient()
    query = "Qdrant vector search"
    docs = [
        "Qdrant provides vector search and payload filtering",
        "Recipe for chocolate cake",
        "Vector search engines like Qdrant and Milvus",
    ]
    scores = client.rerank_sync(query, docs)
    assert len(scores) == 3
    # First doc should have higher overlap than the chocolate cake recipe
    assert scores[0] > scores[1]
    assert 0.0 <= scores[0] <= 1.0


def test_inference_embedding_service_with_mock_client():
    mock_client = MockInferenceClient(dimension=384)
    svc = InferenceEmbeddingService(client=mock_client, dimension=384)
    assert svc.get_dimension() == 384

    dense = svc.embed_query("Hello")
    assert len(dense) == 384

    dense_dual, sparse_dual = svc.embed_query_dual("Hello world")
    assert len(dense_dual) == 384
    assert sparse_dual is not None

    texts_dense, texts_sparse = svc.embed_texts_dual(["One", "Two"])
    assert len(texts_dense) == 2
    assert texts_sparse is not None
    assert len(texts_sparse) == 2


def test_deterministic_mock_dual_embedding_service():
    svc = DeterministicMockDualEmbeddingService(dimension=384)
    assert svc.get_dimension() == 384

    dense, sparse = svc.embed_query_dual("What is doc-nexus?")
    assert len(dense) == 384
    assert sparse is not None
    assert len(sparse.indices) > 0

    batch_dense, batch_sparse = svc.embed_texts_dual(["Doc 1", "Doc 2"])
    assert len(batch_dense) == 2
    assert batch_sparse is not None
    assert len(batch_sparse) == 2


@pytest.mark.asyncio
async def test_inference_client_transport_error_handling():
    # Point to a dead/nonexistent port to test error handling
    client = InferenceClient(base_url="http://127.0.0.1:59999", timeout=0.2, max_retries=0)
    with pytest.raises(InferenceUnavailable):
        await client.embed(["test"])
    await client.aclose()


def test_inference_client_extract_rerank_scores():
    body = {
        "results": [
            {"index": 1, "score": 0.3},
            {"index": 0, "score": 0.8},
        ]
    }
    # Must restore original index order: [0.8, 0.3]
    scores = InferenceClient._extract_rerank_scores(body, expected=2)
    assert scores == [0.8, 0.3]


def test_inference_client_raise_for_status():
    class DummyResponse:
        def __init__(self, status_code, json_data):
            self.status_code = status_code
            self._json = json_data

        def json(self):
            return self._json

    with pytest.raises(InferenceUnavailable):
        InferenceClient._raise_for(DummyResponse(503, {"error": "model loading"}), "test")

    with pytest.raises(InferenceRequestError):
        InferenceClient._raise_for(DummyResponse(400, {"error": "bad request"}), "test")
