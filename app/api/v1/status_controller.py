from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_ingest_service, get_tenant_id
from app.schemas.ingest import JobStatusResponse
from app.services.ingest_service import IngestionService

router = APIRouter()


@router.get(
    "/status/{job_id}",
    response_model=JobStatusResponse,
    summary="Get status of an ingestion job",
    description="Check the current progress of a document ingestion job for the authenticated tenant.",
)
async def get_job_status(
    job_id: str,
    tenant_id: str = Depends(get_tenant_id),
    ingest_service: IngestionService = Depends(get_ingest_service),
) -> JobStatusResponse:
    job = await ingest_service.get_job(job_id=job_id, tenant_id=tenant_id)

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found for tenant '{tenant_id}'.",
        )

    return JobStatusResponse(
        job_id=job.id,
        status=job.status,
        document_id=job.document_id,
        tenant_id=job.tenant_id,
        product_id=job.product_id,
        chunks_created=job.chunks_created,
        error_message=job.error_message,
        created_at=job.created_at,
        completed_at=job.completed_at,
    )
