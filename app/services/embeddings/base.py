from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.inference_client import SparseVector


class BaseEmbeddingService(ABC):
    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of text passages into dense vectors."""

    @abstractmethod
    def embed_query(self, query: str) -> list[float]:
        """Embed a single search query into a dense vector."""

    def embed_texts_dual(
        self, texts: list[str]
    ) -> tuple[list[list[float]], list[SparseVector] | None]:
        """Embed a batch of texts into dense vectors and optional sparse vectors."""
        dense = self.embed_texts(texts)
        return dense, None

    def embed_query_dual(
        self, query: str
    ) -> tuple[list[float], SparseVector | None]:
        """Embed a single query into a dense vector and optional sparse vector."""
        dense = self.embed_query(query)
        return dense, None

    @abstractmethod
    def get_dimension(self) -> int:
        """Returns the embedding vector dimension."""
