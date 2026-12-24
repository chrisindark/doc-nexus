from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

from qdrant_client.http import models

from app.config import get_settings
from app.services.chunker import DocumentChunk
from app.services.qdrant.base import BaseCollection, ScoredChunkResult
from app.services.qdrant.qdrant_client_service import QdrantClientService

if TYPE_CHECKING:
    from app.services.inference_client import SparseVector

logger = logging.getLogger(__name__)
settings = get_settings()


class DocumentChunksCollection(QdrantClientService, BaseCollection):
    """
    Manages the document chunks collection in Qdrant with dual vectors (dense + sparse).
    Inherits directly from QdrantClientService to leverage low-level CRUD operations,
    server-side RRF fusion querying, and connection pooling without extra delegation boilerplate.
    """

    def __init__(
        self,
        client_service: QdrantClientService | None = None,
        collection_name: str | None = None,
        dimension: int | None = None,
        client: Any | None = None,
        url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        if client_service is not None:
            super().__init__(client=client_service.client)
        else:
            super().__init__(url=url, api_key=api_key, client=client)

        self.collection_name = collection_name or settings.QDRANT_COLLECTION_NAME
        self.dimension = dimension or settings.EMBEDDING_DIMENSION

        self.ensure_collection()

    @property
    def client_service(self) -> QdrantClientService:
        """Self-reference property for backward compatibility with existing callers."""
        return self

    def ensure_collection(self) -> None:
        """Create or verify the collection schema and indexes."""
        if not self.collection_exists(self.collection_name):
            logger.info(
                "Creating Qdrant collection: %s (dim=%d, dual-vector dense+sparse)",
                self.collection_name,
                self.dimension,
            )
            self.create_collection(
                collection_name=self.collection_name,
                vectors_config={
                    "dense": models.VectorParams(
                        size=self.dimension,
                        distance=models.Distance.COSINE,
                    ),
                },
                sparse_vectors_config={
                    "sparse": models.SparseVectorParams(
                        modifier=models.Modifier.IDF,
                    ),
                },
            )
            # Create payload keyword indexes for high-speed multi-tenant filtered lookups

        # Ensure indexes exist for existing collections too (idempotent on Qdrant).
        for field in ["tenant_id", "product_id", "subject", "document_id"]:
            self._ensure_payload_index(field)

    def _ensure_payload_index(self, field: str) -> None:
        field_schema: Any = models.PayloadSchemaType.KEYWORD
        if field == "tenant_id" and hasattr(models, "KeywordIndexParams"):
            try:
                field_schema = models.KeywordIndexParams(
                    type=models.KeywordIndexType.KEYWORD,
                    is_tenant=True,
                )
            except Exception:
                field_schema = models.PayloadSchemaType.KEYWORD
        try:
            self.create_payload_index(
                collection_name=self.collection_name,
                field_name=field,
                field_schema=field_schema,
            )
        except Exception as ex:
            logger.debug("Index creation for %s (%s): %s", field, field_schema, ex)
            if field_schema is not models.PayloadSchemaType.KEYWORD:
                try:
                    self.create_payload_index(
                        collection_name=self.collection_name,
                        field_name=field,
                        field_schema=models.PayloadSchemaType.KEYWORD,
                    )
                except Exception as fallback_ex:
                    logger.debug("Fallback index creation for %s: %s", field, fallback_ex)

    def upsert_chunks(
        self,
        chunks: list[DocumentChunk],
        embeddings: list[list[float]],
        sparse_embeddings: list[SparseVector] | None = None,
    ) -> None:
        """Store chunk vectors (dense + optional sparse) and payload."""
        if not chunks:
            return

        points: list[models.PointStruct] = []
        for i, (chunk, embedding) in enumerate(zip(chunks, embeddings, strict=False)):
            payload: dict[str, Any] = {
                **(chunk.metadata or {}),
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "tenant_id": chunk.tenant_id,
                "product_id": chunk.product_id,
                "subject": chunk.subject,
                "filename": chunk.filename,
                "page_number": chunk.page_number,
                "chunk_index": chunk.chunk_index,
                "start_char": chunk.start_char,
                "end_char": chunk.end_char,
                "source_sha256": chunk.source_sha256,
                "text": chunk.text,
                "metadata": chunk.metadata,
            }

            try:
                point_id = str(uuid.UUID(chunk.chunk_id))
            except ValueError:
                point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk.chunk_id))

            vector: dict[str, Any] = {"dense": embedding}
            if sparse_embeddings and i < len(sparse_embeddings):
                sp = sparse_embeddings[i]
                if sp and sp.indices:
                    vector["sparse"] = models.SparseVector(
                        indices=sp.indices,
                        values=sp.values,
                    )

            points.append(
                models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=payload,
                )
            )

        self.upsert(
            collection_name=self.collection_name,
            points=points,
            wait=True,
        )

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
        """Perform hybrid RRF or similarity search strictly partitioned by tenant_id."""
        must_conditions: list[models.Condition] = [
            models.FieldCondition(
                key="tenant_id",
                match=models.MatchValue(value=tenant_id),
            )
        ]

        if product_id:
            must_conditions.append(
                models.FieldCondition(
                    key="product_id",
                    match=models.MatchValue(value=product_id),
                )
            )

        if subject:
            must_conditions.append(
                models.FieldCondition(
                    key="subject",
                    match=models.MatchValue(value=subject),
                )
            )

        if document_ids:
            must_conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=document_ids),
                )
            )

        query_filter = models.Filter(must=must_conditions)

        response = None
        # Attempt server-side RRF hybrid search when sparse vector is present
        if sparse_vector and sparse_vector.indices:
            prefetch = [
                models.Prefetch(
                    query=query_vector,
                    using="dense",
                    filter=query_filter,
                    limit=max(limit * 3, 25),
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=sparse_vector.indices,
                        values=sparse_vector.values,
                    ),
                    using="sparse",
                    filter=query_filter,
                    limit=max(limit * 3, 25),
                ),
            ]
            try:
                response = self.query_points(
                    collection_name=self.collection_name,
                    prefetch=prefetch,
                    query=models.FusionQuery(fusion=models.Fusion.RRF),
                    limit=limit,
                    with_payload=True,
                )
            except Exception as ex:
                logger.warning("Hybrid RRF query failed (%s), falling back to dense", ex)

        if response is None:
            # Fallback to dense-only query
            try:
                response = self.query_points(
                    collection_name=self.collection_name,
                    query=query_vector,
                    using="dense",
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )
            except Exception:
                # In case collection has unnamed vector
                response = self.query_points(
                    collection_name=self.collection_name,
                    query=query_vector,
                    query_filter=query_filter,
                    limit=limit,
                    with_payload=True,
                )

        results: list[ScoredChunkResult] = []
        for pt in response.points:
            payload = pt.payload or {}
            start_char = payload.get("start_char")
            end_char = payload.get("end_char")
            results.append(
                ScoredChunkResult(
                    chunk_id=str(payload.get("chunk_id", pt.id)),
                    document_id=str(payload.get("document_id", "")),
                    score=float(pt.score) if pt.score is not None else 0.0,
                    text=str(payload.get("text", "")),
                    metadata=payload,
                    start_char=int(start_char) if start_char is not None else None,
                    end_char=int(end_char) if end_char is not None else None,
                    source_sha256=payload.get("source_sha256"),
                )
            )

        return results

    def delete_by_document(self, document_id: str, tenant_id: str) -> None:
        """Deletes chunks for a document scoped to tenant_id."""
        filter_condition = models.Filter(
            must=[
                models.FieldCondition(
                    key="tenant_id", match=models.MatchValue(value=tenant_id)
                ),
                models.FieldCondition(
                    key="document_id", match=models.MatchValue(value=document_id)
                ),
            ]
        )
        self.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(filter=filter_condition),
            wait=True,
        )
