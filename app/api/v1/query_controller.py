from fastapi import APIRouter, Depends, status

from app.api.dependencies import get_product_id, get_query_service, get_tenant_id
from app.schemas.query import QueryFilters, QueryRequest, QueryResponse
from app.services.query_service import QueryService

router = APIRouter()


@router.post(
    "/query",
    response_model=QueryResponse,
    status_code=status.HTTP_200_OK,
    summary="Query documents with multi-tenant isolation",
    description="Search across indexed document chunks strictly isolated by tenant and product/subject filters.",
)
async def query_documents(
    request: QueryRequest,
    tenant_id: str = Depends(get_tenant_id),
    header_product_id: str | None = Depends(get_product_id),
    query_service: QueryService = Depends(get_query_service),
) -> QueryResponse:
    # Build or adapt filters
    filters = request.filters or QueryFilters()

    # If product_id was not explicitly passed in body filter, use header scope if present
    if not filters.product_id and header_product_id:
        filters.product_id = header_product_id

    response = await query_service.query_documents(
        query=request.query,
        tenant_id=tenant_id,
        filters=filters,
        top_k=request.top_k,
        min_confidence=request.min_confidence,
        top_claims=request.top_claims,
    )

    return response
