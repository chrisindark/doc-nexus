from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    status,
)

from app.api.dependencies import get_ingest_service, get_product_id, get_tenant_id
from app.config import get_settings
from app.core.validation import sanitize_filename, validate_path_segment
from app.schemas.ingest import IngestRequest, IngestResponse
from app.services.ingest_service import IngestionService

router = APIRouter()
settings = get_settings()


@router.post(
    "/ingest",
    response_model=IngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest a document asynchronously",
    description="Accepts a document (PDF, MD, HTML, TXT) and enqueues background processing. Returns a job ID.",
)
async def ingest_document(
    background_tasks: BackgroundTasks,
    request: IngestRequest = Depends(IngestRequest.as_form),
    tenant_id: str = Depends(get_tenant_id),
    header_product_id: str | None = Depends(get_product_id),
    ingest_service: IngestionService = Depends(get_ingest_service),
) -> IngestResponse:
    target_product_id = request.product_id or header_product_id
    if not target_product_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="product_id must be provided via form field 'product_id' or 'X-Product-ID' header.",
        )
    try:
        target_product_id = validate_path_segment(target_product_id, "product_id")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if not request.file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is missing from upload.",
        )
    try:
        filename = sanitize_filename(request.file.filename)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    max_bytes = settings.MAX_UPLOAD_SIZE_BYTES
    file_bytes = await request.file.read(max_bytes + 1)
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(file_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds the maximum allowed size of {max_bytes} bytes.",
        )

    # Parse optional metadata JSON via request schema helper
    try:
        custom_metadata = request.parse_metadata()
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    job = await ingest_service.ingest_document(
        tenant_id=tenant_id,
        product_id=target_product_id,
        filename=filename,
        content_type=request.file.content_type or "application/octet-stream",
        file_bytes=file_bytes,
        subject=request.subject,
        custom_metadata=custom_metadata,
        background_tasks=background_tasks,
        trigger_type=request.trigger_type,
    )

    return IngestResponse(
        job_id=job.id,
        status=job.status,
        document_id=job.document_id,
        tenant_id=job.tenant_id,
        product_id=job.product_id,
        filename=filename,
        created_at=job.created_at,
    )
