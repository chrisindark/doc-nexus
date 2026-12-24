from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_ingest_service, get_product_id, get_tenant_id
from app.schemas.document import (
    DocumentListResponse,
    DocumentResponse,
    SpanResponse,
)
from app.services.ingest_service import IngestionService

router = APIRouter()


@router.get(
    "/documents",
    response_model=DocumentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List ingested documents",
    description="List documents belonging to the authenticated tenant, optionally filtered by product_id or subject.",
)
async def list_documents(
    tenant_id: str = Depends(get_tenant_id),
    header_product_id: str | None = Depends(get_product_id),
    product_id: str | None = Query(
        None, description="Filter by product_id (falls back to X-Product-ID)"
    ),
    subject: str | None = Query(None, description="Filter by subject classification"),
    limit: int = Query(50, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    ingest_service: IngestionService = Depends(get_ingest_service),
) -> DocumentListResponse:
    effective_product_id = product_id or header_product_id
    docs, total = await ingest_service.list_documents(
        tenant_id=tenant_id,
        product_id=effective_product_id,
        subject=subject,
        limit=limit,
        offset=offset,
    )
    return DocumentListResponse(
        tenant_id=tenant_id,
        documents=[DocumentResponse.from_model(d) for d in docs],
        total=total,
    )


@router.get(
    "/documents/{document_id}/span",
    response_model=SpanResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify an exact source span",
    description=(
        "Return the exact canonical source text at [start_char, end_char) and its "
        "SHA-256 so clients can independently verify verbatim claims."
    ),
)
async def get_document_span(
    document_id: str,
    start: int = Query(..., ge=0, description="Inclusive start character offset"),
    end: int = Query(..., ge=1, description="Exclusive end character offset"),
    expected_sha256: str | None = Query(
        None,
        description="Optional expected SHA-256 of the returned span text",
    ),
    tenant_id: str = Depends(get_tenant_id),
    ingest_service: IngestionService = Depends(get_ingest_service),
) -> SpanResponse:
    try:
        result = await ingest_service.get_document_span(
            document_id=document_id,
            tenant_id=tenant_id,
            start_char=start,
            end_char=end,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found for this tenant.",
        )

    doc, span_text, extracted_hash, span_hash, source_hash = result
    return SpanResponse(
        document_id=doc.id,
        tenant_id=doc.tenant_id,
        start_char=start,
        end_char=end,
        text=span_text,
        span_sha256=span_hash,
        source_sha256=source_hash,
        extracted_text_sha256=extracted_hash,
        verified=(span_hash == expected_sha256) if expected_sha256 else None,
    )


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get document details",
    description="Retrieve document metadata and chunk stats scoped to the tenant.",
)
async def get_document(
    document_id: str,
    tenant_id: str = Depends(get_tenant_id),
    ingest_service: IngestionService = Depends(get_ingest_service),
) -> DocumentResponse:
    doc = await ingest_service.get_document(
        document_id=document_id, tenant_id=tenant_id
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found for this tenant.",
        )
    return DocumentResponse.from_model(doc)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document",
    description="Deletes a document from SQL and cascades removal of all its chunks in Qdrant.",
)
async def delete_document(
    document_id: str,
    tenant_id: str = Depends(get_tenant_id),
    ingest_service: IngestionService = Depends(get_ingest_service),
):
    deleted = await ingest_service.delete_document(
        document_id=document_id, tenant_id=tenant_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' not found for this tenant.",
        )
