import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DocumentResponse(BaseModel):
    id: str = Field(..., description="Unique document UUID")
    tenant_id: str = Field(..., description="Tenant owner ID")
    product_id: str = Field(..., description="Product scope ID")
    subject: str | None = Field(None, description="Optional subject classification")
    filename: str = Field(..., description="Original file name")
    content_type: str = Field(..., description="MIME content type")
    file_size: int = Field(0, description="File size in bytes")
    chunk_count: int = Field(0, description="Number of indexed vector chunks")
    content_sha256: str | None = Field(
        None, description="SHA-256 of the original uploaded document bytes"
    )
    extracted_text_sha256: str | None = Field(
        None, description="SHA-256 of the canonical extracted source text"
    )
    metadata: dict[str, Any] | None = Field(
        None, description="Custom metadata attributes"
    )
    created_at: datetime = Field(..., description="Timestamp when document was uploaded")

    @classmethod
    def from_model(cls, doc) -> "DocumentResponse":
        meta = None
        if doc.metadata_json:
            try:
                meta = json.loads(doc.metadata_json)
            except Exception:
                meta = None

        return cls(
            id=doc.id,
            tenant_id=doc.tenant_id,
            product_id=doc.product_id,
            subject=doc.subject,
            filename=doc.filename,
            content_type=doc.content_type,
            file_size=doc.file_size,
            chunk_count=doc.chunk_count,
            content_sha256=doc.content_sha256,
            extracted_text_sha256=doc.extracted_text_sha256,
            metadata=meta,
            created_at=doc.created_at,
        )


class SpanResponse(BaseModel):
    document_id: str = Field(..., description="Source document identifier")
    tenant_id: str = Field(..., description="Tenant owner ID")
    start_char: int = Field(..., description="Inclusive start offset in canonical source text")
    end_char: int = Field(..., description="Exclusive end offset in canonical source text")
    text: str = Field(..., description="Exact canonical source text slice")
    span_sha256: str = Field(..., description="SHA-256 of the returned text slice")
    source_sha256: str | None = Field(
        None, description="SHA-256 of the original uploaded document bytes"
    )
    extracted_text_sha256: str | None = Field(
        None, description="SHA-256 of the canonical extracted source text"
    )
    verified: bool | None = Field(
        None,
        description="True/False when expected_sha256 was supplied, otherwise null",
    )


class DocumentListResponse(BaseModel):
    tenant_id: str = Field(..., description="Tenant owner ID")
    documents: list[DocumentResponse] = Field(
        default_factory=list, description="List of documents"
    )
    total: int = Field(0, description="Total documents matching criteria")
