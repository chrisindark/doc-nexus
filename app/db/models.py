import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.db.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def generate_uuid() -> str:
    return str(uuid.uuid4())


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(128), nullable=False, index=True)
    product_id = Column(String(128), nullable=False, index=True)
    subject = Column(String(128), nullable=True, index=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=False)
    file_path = Column(String(512), nullable=False)
    file_size = Column(Integer, nullable=False, default=0)
    metadata_json = Column(Text, nullable=True)
    chunk_count = Column(Integer, nullable=False, default=0)
    content_sha256 = Column(String(64), nullable=True)
    extracted_text_sha256 = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    jobs = relationship("IngestionJob", back_populates="document", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_doc_tenant_product", "tenant_id", "product_id"),
        Index("ix_doc_tenant_subject", "tenant_id", "subject"),
        Index("ix_doc_tenant_content_sha", "tenant_id", "content_sha256"),
    )


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    tenant_id = Column(String(128), nullable=False, index=True)
    product_id = Column(String(128), nullable=False, index=True)
    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(32), nullable=False, default="pending", index=True)
    # status values: 'pending', 'processing', 'completed', 'failed'
    error_message = Column(Text, nullable=True)
    chunks_created = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    document = relationship("Document", back_populates="jobs")

    __table_args__ = (
        Index("ix_job_tenant_status", "tenant_id", "status"),
    )
