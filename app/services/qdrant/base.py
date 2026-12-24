from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from app.services.chunker import DocumentChunk

if TYPE_CHECKING:
    from app.services.inference_client import SparseVector


class ScoredChunkResult(BaseModel):
    chunk_id: str
    document_id: str
    score: float
    text: str
    metadata: dict[str, Any]
    start_char: int | None = None
    end_char: int | None = None
    source_sha256: str | None = None


class BaseCollection(ABC):
    """
    Abstract interface for Qdrant collection implementations.
    """

    @abstractmethod
    def ensure_collection(self) -> None:
        """Create or verify the collection schema and indexes."""

    @abstractmethod
    def upsert_chunks(
        self,
        chunks: list[DocumentChunk],
        embeddings: list[list[float]],
        sparse_embeddings: list[SparseVector] | None = None,
    ) -> None:
        """Store chunk vectors and associated payload."""

    @abstractmethod
    def search(
        self,
        query_vector: list[float],
        tenant_id: str,
        sparse_vector: SparseVector | None = None,
        product_id: str | None = None,
        subject: str | None = None,
        document_ids: list[str] | None = None,
        limit: int = 5,
    ) -> list[ScoredChunkResult]:
        """Perform similarity search strictly partitioned by tenant_id."""

    @abstractmethod
    def delete_by_document(self, document_id: str, tenant_id: str) -> None:
        """Delete all chunks belonging to a document."""
