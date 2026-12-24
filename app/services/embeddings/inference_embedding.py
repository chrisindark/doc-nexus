from __future__ import annotations

import logging

from app.config import get_settings
from app.services.embeddings.base import BaseEmbeddingService
from app.services.inference_client import (
    InferenceClient,
    MockInferenceClient,
    SparseVector,
)

logger = logging.getLogger(__name__)
settings = get_settings()


class InferenceEmbeddingService(BaseEmbeddingService):
    """
    Embedding service powered by the shared inference-platform sidecar over HTTP.
    Produces single-trip dense vectors (384-dim) and BM25 sparse vectors.
    """

    def __init__(
        self,
        client: InferenceClient | None = None,
        dimension: int | None = None,
    ) -> None:
        self.client = client or InferenceClient()
        self.dimension = dimension or settings.EMBEDDING_DIMENSION

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self.client.embed_sync(texts)
        if isinstance(vectors, list):
            return vectors
        return vectors.dense

    def embed_query(self, query: str) -> list[float]:
        vectors = self.client.embed_sync([query])
        dense = vectors if isinstance(vectors, list) else vectors.dense
        return dense[0] if dense else []

    def embed_texts_dual(
        self, texts: list[str]
    ) -> tuple[list[list[float]], list[SparseVector] | None]:
        if not texts:
            return [], None
        res = self.client.embed_dual_sync(texts)
        return res.dense, res.sparse

    def embed_query_dual(
        self, query: str
    ) -> tuple[list[float], SparseVector | None]:
        res = self.client.embed_dual_sync([query])
        dense = res.dense[0] if res.dense else []
        sparse = res.sparse[0] if res.sparse else None
        return dense, sparse

    def get_dimension(self) -> int:
        return self.dimension


class DeterministicMockDualEmbeddingService(BaseEmbeddingService):
    """
    Deterministic mock embedding service providing dual dense and sparse vectors
    for offline tests without any network calls.
    """

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension
        self.mock_client = MockInferenceClient(dimension=dimension)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        res = self.mock_client.embed_sync(texts)
        return res if isinstance(res, list) else res.dense

    def embed_query(self, query: str) -> list[float]:
        res = self.mock_client.embed_sync([query])
        dense = res if isinstance(res, list) else res.dense
        return dense[0] if dense else []

    def embed_texts_dual(
        self, texts: list[str]
    ) -> tuple[list[list[float]], list[SparseVector] | None]:
        res = self.mock_client.embed_dual_sync(texts)
        return res.dense, res.sparse

    def embed_query_dual(
        self, query: str
    ) -> tuple[list[float], SparseVector | None]:
        res = self.mock_client.embed_dual_sync([query])
        return res.dense[0], (res.sparse[0] if res.sparse else None)

    def get_dimension(self) -> int:
        return self.dimension
