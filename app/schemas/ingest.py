import json
from datetime import datetime
from enum import Enum
from typing import Any

from fastapi import File, Form, UploadFile
from pydantic import BaseModel, Field


class TaskTriggerType(str, Enum):
    BACKGROUND = "background"
    ASYNC = "async"
    CELERY = "celery"


class IngestRequest(BaseModel):
    """
    Request model for document ingestion encapsulating uploaded file,
    routing scopes, metadata, and task execution trigger mode.
    """

    file: UploadFile = Field(..., description="Document file to ingest (PDF, MD, HTML, TXT)")
    product_id: str | None = Field(
        None, description="Product scope (can also be passed via X-Product-ID header)"
    )
    subject: str | None = Field(
        None, description="Optional document subject (e.g. 'billing', 'api')"
    )
    metadata: str | None = Field(
        None, description="Optional JSON string of additional metadata"
    )
    trigger_type: TaskTriggerType = Field(
        default=TaskTriggerType.BACKGROUND,
        description="Task execution mode: 'background' (FastAPI BackgroundTasks), 'async' (asyncio.create_task), or 'celery' (Celery task queue)",
    )

    model_config = {"arbitrary_types_allowed": True}

    @classmethod
    def as_form(
        cls,
        file: UploadFile = File(..., description="Document file to ingest"),
        product_id: str | None = Form(
            None, description="Product scope (can also be passed via X-Product-ID)"
        ),
        subject: str | None = Form(
            None, description="Optional document subject (e.g. 'billing', 'api')"
        ),
        metadata: str | None = Form(
            None, description="Optional JSON string of additional metadata"
        ),
        trigger_type: TaskTriggerType = Form(
            TaskTriggerType.BACKGROUND,
            description="Task execution mode: 'background', 'async', or 'celery'",
        ),
    ) -> "IngestRequest":
        return cls(
            file=file,
            product_id=product_id,
            subject=subject,
            metadata=metadata,
            trigger_type=trigger_type,
        )

    def parse_metadata(self) -> dict[str, Any] | None:
        """
        Parses and validates the optional metadata JSON string into a dictionary.
        Raises ValueError if invalid JSON or not a JSON object.
        """
        if not self.metadata:
            return None
        try:
            parsed = json.loads(self.metadata)
            if not isinstance(parsed, dict):
                raise ValueError("Metadata must be a JSON object")
            return parsed
        except Exception as e:
            raise ValueError(f"Invalid metadata JSON: {e!s}") from e


class IngestResponse(BaseModel):
    job_id: str = Field(..., description="Unique asynchronous job identifier")
    status: str = Field(
        ..., description="Job status: pending, processing, completed, failed"
    )
    document_id: str = Field(..., description="Created document ID")
    tenant_id: str = Field(..., description="Owning tenant ID")
    product_id: str = Field(..., description="Product ID scope")
    filename: str = Field(..., description="Original filename")
    created_at: datetime = Field(..., description="Timestamp when job was enqueued")


class JobStatusRequest(BaseModel):
    job_id: str = Field(..., description="Unique asynchronous job identifier")


class JobStatusResponse(BaseModel):
    job_id: str = Field(..., description="Job identifier")
    status: str = Field(
        ..., description="Current job status: pending, processing, completed, failed"
    )
    document_id: str = Field(..., description="Target document ID")
    tenant_id: str = Field(..., description="Owning tenant ID")
    product_id: str = Field(..., description="Product ID")
    chunks_created: int = Field(
        0, description="Total chunks ingested into vector store"
    )
    error_message: str | None = Field(
        None, description="Error details if status is failed"
    )
    created_at: datetime = Field(..., description="Job created timestamp")
    completed_at: datetime | None = Field(None, description="Job completion timestamp")
