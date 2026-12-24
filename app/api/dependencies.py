from functools import lru_cache

from fastapi import Depends, Header, HTTPException, status

from app.config import get_settings
from app.core.validation import validate_path_segment
from app.services.db_service import DatabaseService
from app.services.embeddings import (
    BaseEmbeddingService,
    DeterministicMockDualEmbeddingService,
    InferenceEmbeddingService,
)
from app.services.inference_client import InferenceClient, MockInferenceClient
from app.services.ingest_service import IngestionService
from app.services.qdrant import (
    BaseCollection,
    DocumentChunksCollection,
    QdrantClientService,
)
from app.services.query_service import QueryService
from app.services.reranker import RerankerService
from app.services.span_merger import SpanMerger

settings = get_settings()


def get_tenant_id(x_tenant_id: str | None = Header(None, alias="X-Tenant-ID")) -> str:
    """
    Extracts and validates X-Tenant-ID from request headers.
    Enforces strict multi-tenant context boundary.
    """
    if not x_tenant_id or not x_tenant_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Header 'X-Tenant-ID' is required for multi-tenant isolation.",
        )
    try:
        return validate_path_segment(x_tenant_id, "X-Tenant-ID")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


def get_product_id(
    x_product_id: str | None = Header(None, alias="X-Product-ID"),
) -> str | None:
    """Optional product ID scope header."""
    if x_product_id and x_product_id.strip():
        try:
            return validate_path_segment(x_product_id, "X-Product-ID")
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
    return None


@lru_cache
def get_db_service() -> DatabaseService:
    return DatabaseService()


@lru_cache
def get_inference_client() -> InferenceClient:
    return InferenceClient(base_url=settings.INFERENCE_BASE_URL)


@lru_cache
def get_embedding_service() -> BaseEmbeddingService:
    if settings.PYTHON_ENV == "test":
        return DeterministicMockDualEmbeddingService(
            dimension=settings.EMBEDDING_DIMENSION
        )
    return InferenceEmbeddingService(
        client=get_inference_client(),
        dimension=settings.EMBEDDING_DIMENSION,
    )


@lru_cache
def get_span_merger() -> SpanMerger:
    return SpanMerger()


@lru_cache
def get_reranker_service() -> RerankerService:
    if settings.PYTHON_ENV == "test":
        return RerankerService(
            client=MockInferenceClient(dimension=settings.EMBEDDING_DIMENSION),
            confidence_threshold=settings.RERANKER_CONFIDENCE_THRESHOLD,
        )
    return RerankerService(
        client=get_inference_client(),
        confidence_threshold=settings.RERANKER_CONFIDENCE_THRESHOLD,
    )


@lru_cache
def get_qdrant_client_service() -> QdrantClientService:
    return QdrantClientService()


def get_document_chunks_collection(
    client_service: QdrantClientService = Depends(get_qdrant_client_service),
) -> BaseCollection:
    return DocumentChunksCollection(
        client_service=client_service,
        collection_name=settings.QDRANT_COLLECTION_NAME,
        dimension=settings.EMBEDDING_DIMENSION,
    )


def get_ingest_service(
    db_service: DatabaseService = Depends(get_db_service),
    embedding_service: BaseEmbeddingService = Depends(get_embedding_service),
    document_chunks_collection: BaseCollection = Depends(
        get_document_chunks_collection
    ),
) -> IngestionService:
    return IngestionService(
        db_service=db_service,
        embedding_service=embedding_service,
        document_chunks_collection=document_chunks_collection,
    )


def get_query_service(
    embedding_service: BaseEmbeddingService = Depends(get_embedding_service),
    document_chunks_collection: BaseCollection = Depends(
        get_document_chunks_collection
    ),
    span_merger: SpanMerger = Depends(get_span_merger),
    reranker_service: RerankerService = Depends(get_reranker_service),
) -> QueryService:
    return QueryService(
        embedding_service=embedding_service,
        document_chunks_collection=document_chunks_collection,
        span_merger=span_merger,
        reranker_service=reranker_service,
    )
