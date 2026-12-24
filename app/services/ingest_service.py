import asyncio
import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.validation import (
    ensure_within_root,
    sanitize_filename,
    validate_path_segment,
)
from app.db.models import Document, IngestionJob, utc_now
from app.schemas.ingest import TaskTriggerType
from app.services.chunker import RecursiveCharacterChunker
from app.services.db_service import DatabaseService
from app.services.embeddings.base import BaseEmbeddingService
from app.services.parsers.factory import get_parser_for_filename
from app.services.qdrant import BaseCollection, DocumentChunksCollection

logger = logging.getLogger(__name__)
settings = get_settings()


def _write_upload(path: Path, file_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(file_bytes)


class IngestionService:
    """
    Ingestion service managing the complete document ingestion lifecycle:
    - Persistence and table CRUD operations for Document and IngestionJob
    - File storage and chunking
    - Embedding extraction and vector indexing
    - Task dispatching (FastAPI BackgroundTasks, asyncio task, Celery)
    """

    def __init__(
        self,
        embedding_service: BaseEmbeddingService,
        document_chunks_collection: BaseCollection | None = None,
        db_service: DatabaseService | None = None,
        chunker: RecursiveCharacterChunker | None = None,
    ):
        self.embedding_service = embedding_service
        self.document_chunks_collection = (
            document_chunks_collection or DocumentChunksCollection()
        )
        self.db_service = db_service or DatabaseService()
        self.chunker = chunker or RecursiveCharacterChunker(
            chunk_size=settings.CHUNK_SIZE,
            chunk_overlap=settings.CHUNK_OVERLAP,
        )
        self._background_tasks: set[asyncio.Task] = set()

    # ---------------------------------------------------------
    # Database Table CRUD Operations (Document & IngestionJob)
    # ---------------------------------------------------------

    async def create_document(
        self,
        tenant_id: str,
        product_id: str,
        filename: str,
        content_type: str,
        file_path: str,
        file_size: int,
        subject: str | None = None,
        metadata_json: str | None = None,
        content_sha256: str | None = None,
        session: AsyncSession | None = None,
    ) -> Document:
        """Create and persist a Document record."""
        doc = Document(
            tenant_id=tenant_id,
            product_id=product_id,
            subject=subject,
            filename=filename,
            content_type=content_type,
            file_path=file_path,
            file_size=file_size,
            metadata_json=metadata_json,
            content_sha256=content_sha256,
        )
        if session is not None:
            session.add(doc)
            await session.flush()
            return doc

        async with self.db_service.session() as s:
            s.add(doc)
            await s.commit()
            await s.refresh(doc)
            return doc

    async def create_job(
        self,
        tenant_id: str,
        product_id: str,
        document_id: str,
        status: str = "pending",
        session: AsyncSession | None = None,
    ) -> IngestionJob:
        """Create and persist an IngestionJob record."""
        job = IngestionJob(
            tenant_id=tenant_id,
            product_id=product_id,
            document_id=document_id,
            status=status,
        )
        if session is not None:
            session.add(job)
            await session.flush()
            return job

        async with self.db_service.session() as s:
            s.add(job)
            await s.commit()
            await s.refresh(job)
            return job

    async def create_document_and_job(
        self,
        tenant_id: str,
        product_id: str,
        filename: str,
        content_type: str,
        file_bytes: bytes,
        subject: str | None = None,
        custom_metadata: dict[str, Any] | None = None,
        db: AsyncSession | None = None,
        session: AsyncSession | None = None,
    ) -> IngestionJob:
        """
        Saves the file to persistent disk storage and creates Document and IngestionJob
        database records using the injected db_service session.
        """
        tenant_id = validate_path_segment(tenant_id, "tenant_id")
        product_id = validate_path_segment(product_id, "product_id")
        filename = sanitize_filename(filename)
        content_sha256 = hashlib.sha256(file_bytes).hexdigest()

        storage_root = settings.get_storage_path().resolve()
        storage_dir = ensure_within_root(
            storage_root / tenant_id / product_id, storage_root
        )
        timestamp_prefix = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        stored_name = f"{timestamp_prefix}_{uuid.uuid4().hex[:12]}_{filename}"
        file_path = ensure_within_root(storage_dir / stored_name, storage_root)

        await asyncio.to_thread(_write_upload, file_path, file_bytes)

        metadata_str = json.dumps(custom_metadata) if custom_metadata else None
        active_session = session or db

        async def _persist(target: AsyncSession) -> IngestionJob:
            doc = Document(
                tenant_id=tenant_id,
                product_id=product_id,
                subject=subject,
                filename=filename,
                content_type=content_type,
                file_path=str(file_path),
                file_size=len(file_bytes),
                metadata_json=metadata_str,
                content_sha256=content_sha256,
            )
            target.add(doc)
            await target.flush()

            job = IngestionJob(
                tenant_id=tenant_id,
                product_id=product_id,
                document_id=doc.id,
                status="pending",
            )
            target.add(job)
            await target.commit()
            await target.refresh(job)
            return job

        try:
            if active_session is not None:
                return await _persist(active_session)
            async with self.db_service.session() as s:
                return await _persist(s)
        except Exception:
            try:
                await asyncio.to_thread(file_path.unlink, missing_ok=True)
            except Exception:
                logger.warning("Could not clean up upload after DB failure: %s", file_path)
            raise

    async def find_duplicate_document(
        self,
        tenant_id: str,
        product_id: str,
        subject: str | None,
        content_sha256: str,
        session: AsyncSession | None = None,
    ) -> Document | None:
        """Find an existing document with identical content in the same scope."""
        stmt = select(Document).where(
            Document.tenant_id == tenant_id,
            Document.product_id == product_id,
            Document.content_sha256 == content_sha256,
        )
        if subject is None:
            stmt = stmt.where(Document.subject.is_(None))
        else:
            stmt = stmt.where(Document.subject == subject)
        stmt = stmt.order_by(Document.created_at.desc()).limit(1)

        if session is not None:
            return (await session.execute(stmt)).scalar_one_or_none()
        async with self.db_service.session() as s:
            return (await s.execute(stmt)).scalar_one_or_none()

    async def get_latest_job_for_document(
        self,
        document_id: str,
        tenant_id: str,
        session: AsyncSession | None = None,
    ) -> IngestionJob | None:
        stmt = (
            select(IngestionJob)
            .where(
                IngestionJob.document_id == document_id,
                IngestionJob.tenant_id == tenant_id,
            )
            .order_by(IngestionJob.created_at.desc())
            .limit(1)
        )
        if session is not None:
            return (await session.execute(stmt)).scalar_one_or_none()
        async with self.db_service.session() as s:
            return (await s.execute(stmt)).scalar_one_or_none()

    async def get_job(
        self,
        job_id: str,
        tenant_id: str | None = None,
        session: AsyncSession | None = None,
    ) -> IngestionJob | None:
        """Fetch an ingestion job by ID, optionally scoped to tenant_id."""
        stmt = select(IngestionJob).where(IngestionJob.id == job_id)
        if tenant_id:
            stmt = stmt.where(IngestionJob.tenant_id == tenant_id)

        if session is not None:
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

        async with self.db_service.session() as s:
            result = await s.execute(stmt)
            return result.scalar_one_or_none()

    async def get_document(
        self,
        document_id: str,
        tenant_id: str | None = None,
        session: AsyncSession | None = None,
    ) -> Document | None:
        """Fetch a document by ID, optionally scoped to tenant_id."""
        stmt = select(Document).where(Document.id == document_id)
        if tenant_id:
            stmt = stmt.where(Document.tenant_id == tenant_id)

        if session is not None:
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

        async with self.db_service.session() as s:
            result = await s.execute(stmt)
            return result.scalar_one_or_none()

    async def list_documents(
        self,
        tenant_id: str,
        product_id: str | None = None,
        subject: str | None = None,
        limit: int = 50,
        offset: int = 0,
        session: AsyncSession | None = None,
    ) -> tuple[list[Document], int]:
        """List documents scoped strictly to tenant_id with optional filters and total count."""
        stmt = (
            select(Document)
            .where(Document.tenant_id == tenant_id)
            .order_by(Document.created_at.desc())
        )
        if product_id:
            stmt = stmt.where(Document.product_id == product_id)
        if subject:
            stmt = stmt.where(Document.subject == subject)

        count_stmt = select(func.count()).select_from(stmt.subquery())

        async def _exec(s: AsyncSession):
            total = (await s.execute(count_stmt)).scalar() or 0
            paged_stmt = stmt.limit(limit).offset(offset)
            docs = (await s.execute(paged_stmt)).scalars().all()
            return list(docs), total

        if session is not None:
            return await _exec(session)

        async with self.db_service.session() as s:
            return await _exec(s)

    async def delete_document(
        self,
        document_id: str,
        tenant_id: str,
        session: AsyncSession | None = None,
    ) -> bool:
        """
        Deletes a document strictly scoped to tenant_id:
        - Deletes Qdrant vectors first (failure aborts deletion to avoid stale search hits)
        - Removes relational record (cascading jobs)
        - Removes file from filesystem if present
        """
        doc = await self.get_document(
            document_id=document_id, tenant_id=tenant_id, session=session
        )
        if not doc:
            return False

        file_path = doc.file_path

        # 1. Delete vectors first; propagate errors so SQL metadata is not left behind.
        await asyncio.to_thread(
            self.document_chunks_collection.delete_by_document,
            document_id=document_id,
            tenant_id=tenant_id,
        )

        # 2. Delete from relational DB
        async def _del(s: AsyncSession):
            await s.delete(doc)
            await s.commit()

        if session is not None:
            await _del(session)
        else:
            async with self.db_service.session() as s:
                await _del(s)

        # 3. Clean up physical file if it exists
        try:
            p = Path(file_path)
            if await asyncio.to_thread(p.exists):
                await asyncio.to_thread(p.unlink)
        except Exception as e:
            logger.warning("Could not delete file %s: %s", file_path, e)

        return True

    async def update_job_status(
        self,
        job_id: str,
        status: str,
        chunks_created: int | None = None,
        error_message: str | None = None,
        completed_at: datetime | None = None,
        session: AsyncSession | None = None,
    ) -> None:
        """Update job status and progress metrics."""
        values: dict[str, Any] = {"status": status}
        if chunks_created is not None:
            values["chunks_created"] = chunks_created
        if error_message is not None:
            values["error_message"] = error_message
        if completed_at is not None:
            values["completed_at"] = completed_at

        stmt = update(IngestionJob).where(IngestionJob.id == job_id).values(**values)

        if session is not None:
            await session.execute(stmt)
            await session.commit()
            return

        async with self.db_service.session() as s:
            await s.execute(stmt)
            await s.commit()

    async def update_document_chunk_count(
        self,
        document_id: str,
        chunk_count: int,
        extracted_text_sha256: str | None = None,
        content_sha256: str | None = None,
        session: AsyncSession | None = None,
    ) -> None:
        """Update chunk count and content hashes on a document record."""
        values: dict[str, Any] = {"chunk_count": chunk_count}
        if extracted_text_sha256 is not None:
            values["extracted_text_sha256"] = extracted_text_sha256
        if content_sha256 is not None:
            values["content_sha256"] = content_sha256
        stmt = update(Document).where(Document.id == document_id).values(**values)
        if session is not None:
            await session.execute(stmt)
            await session.commit()
            return

        async with self.db_service.session() as s:
            await s.execute(stmt)
            await s.commit()

    async def get_document_span(
        self,
        document_id: str,
        tenant_id: str,
        start_char: int,
        end_char: int,
    ) -> tuple[Document, str, str, str, str] | None:
        """Verify and return an exact canonical source span for a tenant's document."""
        doc = await self.get_document(document_id=document_id, tenant_id=tenant_id)
        if not doc:
            return None
        if start_char < 0 or end_char <= start_char:
            raise ValueError(
                "Invalid span range: require 0 <= start_char < end_char."
            )

        path = Path(doc.file_path)
        if not await asyncio.to_thread(path.exists):
            raise FileNotFoundError("Stored source file is missing.")

        file_bytes = await asyncio.to_thread(path.read_bytes)
        parser = get_parser_for_filename(doc.filename, doc.content_type)
        pages = await asyncio.to_thread(parser.parse, file_bytes, doc.filename)
        canonical_text = await asyncio.to_thread(
            parser.canonical_text, file_bytes, doc.filename, pages
        )
        extracted_hash = hashlib.sha256(
            canonical_text.encode("utf-8")
        ).hexdigest()
        if (
            doc.extracted_text_sha256
            and doc.extracted_text_sha256 != extracted_hash
        ):
            raise RuntimeError(
                "Re-extracted source text hash does not match stored document hash."
            )
        if end_char > len(canonical_text):
            raise ValueError(
                f"Span end {end_char} exceeds canonical source length {len(canonical_text)}."
            )

        span_text = canonical_text[start_char:end_char]
        span_hash = hashlib.sha256(span_text.encode("utf-8")).hexdigest()
        source_hash = doc.content_sha256 or hashlib.sha256(file_bytes).hexdigest()
        return doc, span_text, extracted_hash, span_hash, source_hash

    # ---------------------------------------------------------
    # Task Dispatching (Background, Async, Celery)
    # ---------------------------------------------------------

    async def trigger_job_processing(
        self,
        job_id: str,
        trigger_type: TaskTriggerType | str = TaskTriggerType.BACKGROUND,
        background_tasks: BackgroundTasks | None = None,
    ) -> None:
        """
        Dispatches job processing using the requested mechanism:
        - BACKGROUND: FastAPI BackgroundTasks (falls back to asyncio.create_task if None)
        - ASYNC: Standalone asyncio background task
        - CELERY: Distributed Celery task queue (falls back to asyncio.create_task if unavailable)
        """
        str_trigger = str(trigger_type).lower()
        if "celery" in str_trigger:
            self.trigger_celery_task(job_id)
        elif "async" in str_trigger:
            self.trigger_async_task(job_id)
        else:
            if background_tasks is not None:
                self.trigger_background_task(job_id, background_tasks)
            else:
                self.trigger_async_task(job_id)

    def trigger_background_task(
        self, job_id: str, background_tasks: BackgroundTasks
    ) -> None:
        """Enqueue task using FastAPI BackgroundTasks."""
        background_tasks.add_task(self.process_job_async, job_id)
        logger.info("Enqueued job %s to FastAPI BackgroundTasks", job_id)

    def trigger_async_task(self, job_id: str) -> asyncio.Task:
        """Trigger asynchronous non-blocking task via asyncio event loop."""
        task = asyncio.create_task(self.process_job_async(job_id))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        logger.info("Dispatched job %s to asyncio background task", job_id)
        return task

    def trigger_celery_task(self, job_id: str) -> None:
        """Trigger distributed background worker via Celery."""
        try:
            from app.core.celery_app import process_document_job_celery

            process_document_job_celery.delay(job_id)
            logger.info("Enqueued job %s to Celery queue", job_id)
        except Exception as e:
            logger.warning(
                "Celery task dispatch failed for job %s: %s; falling back to asyncio task",
                job_id,
                e,
            )
            self.trigger_async_task(job_id)

    # ---------------------------------------------------------
    # End-to-End Orchestration & Worker Execution
    # ---------------------------------------------------------

    async def ingest_document(
        self,
        tenant_id: str,
        product_id: str,
        filename: str,
        content_type: str,
        file_bytes: bytes,
        subject: str | None = None,
        custom_metadata: dict[str, Any] | None = None,
        background_tasks: BackgroundTasks | None = None,
        trigger_type: TaskTriggerType | str = TaskTriggerType.BACKGROUND,
    ) -> IngestionJob:
        """
        Complete end-to-end ingestion pipeline:
        1. Detects duplicate content within the tenant/product/subject scope
        2. Persists file to storage and creates Document/IngestionJob records
        3. Dispatches worker task (BackgroundTasks, asyncio task, or Celery)
        """
        tenant_id = validate_path_segment(tenant_id, "tenant_id")
        product_id = validate_path_segment(product_id, "product_id")
        filename = sanitize_filename(filename)
        content_sha256 = hashlib.sha256(file_bytes).hexdigest()

        existing = await self.find_duplicate_document(
            tenant_id=tenant_id,
            product_id=product_id,
            subject=subject,
            content_sha256=content_sha256,
        )
        if existing is not None:
            latest_job = await self.get_latest_job_for_document(
                existing.id, tenant_id
            )
            if latest_job is not None:
                return latest_job
            async with self.db_service.session() as s:
                job = IngestionJob(
                    tenant_id=tenant_id,
                    product_id=product_id,
                    document_id=existing.id,
                    status="completed",
                    chunks_created=existing.chunk_count,
                    completed_at=utc_now(),
                )
                s.add(job)
                await s.commit()
                await s.refresh(job)
                return job

        job = await self.create_document_and_job(
            tenant_id=tenant_id,
            product_id=product_id,
            filename=filename,
            content_type=content_type,
            file_bytes=file_bytes,
            subject=subject,
            custom_metadata=custom_metadata,
        )

        await self.trigger_job_processing(
            job_id=job.id,
            trigger_type=trigger_type,
            background_tasks=background_tasks,
        )

        return job

    async def process_job_async(self, job_id: str) -> None:
        """Background worker task to parse, chunk, embed, and index a document."""
        from app.core.rls import system_rls_context

        with system_rls_context():
            job = await self.get_job(job_id)
            if not job:
                logger.error("Job %s not found for processing", job_id)
                return

            document = await self.get_document(job.document_id)
            if not document:
                logger.error("Document %s not found for job %s", job.document_id, job_id)
                await self.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message="Document record not found",
                    completed_at=utc_now(),
                )
                return

            try:
                # Mark as processing
                await self.update_job_status(job_id=job_id, status="processing")

                # Read raw file bytes off the event loop
                file_bytes = await asyncio.to_thread(
                    Path(document.file_path).read_bytes
                )

                # 1. Parse document off the event loop
                parser = get_parser_for_filename(document.filename, document.content_type)
                pages = await asyncio.to_thread(
                    parser.parse, file_bytes, document.filename
                )
                canonical_text = await asyncio.to_thread(
                    parser.canonical_text, file_bytes, document.filename, pages
                )
                extracted_text_sha256 = hashlib.sha256(
                    canonical_text.encode("utf-8")
                ).hexdigest()
                source_sha256 = (
                    document.content_sha256
                    or hashlib.sha256(file_bytes).hexdigest()
                )

                # 2. Chunk document while preserving exact character offsets
                parsed_meta = (
                    json.loads(document.metadata_json) if document.metadata_json else {}
                )
                chunks = await asyncio.to_thread(
                    self.chunker.chunk_document,
                    pages=pages,
                    document_id=document.id,
                    tenant_id=document.tenant_id,
                    product_id=document.product_id,
                    filename=document.filename,
                    subject=document.subject,
                    custom_metadata=parsed_meta,
                    source_sha256=source_sha256,
                )

                # 3. Generate embeddings & index to Qdrant collection off the event loop
                if chunks:
                    texts = [c.text for c in chunks]
                    embeddings, sparse_embeddings = await asyncio.to_thread(
                        self.embedding_service.embed_texts_dual, texts
                    )
                    await asyncio.to_thread(
                        self.document_chunks_collection.upsert_chunks,
                        chunks=chunks,
                        embeddings=embeddings,
                        sparse_embeddings=sparse_embeddings,
                    )

                # 4. Update status to completed
                await self.update_job_status(
                    job_id=job_id,
                    status="completed",
                    chunks_created=len(chunks),
                    completed_at=utc_now(),
                )
                await self.update_document_chunk_count(
                    document_id=document.id,
                    chunk_count=len(chunks),
                    extracted_text_sha256=extracted_text_sha256,
                    content_sha256=source_sha256,
                )
                logger.info(
                    "Successfully completed ingestion job %s with %d chunks",
                    job_id,
                    len(chunks),
                )

            except Exception as e:
                logger.exception("Failed processing ingestion job %s", job_id)
                await self.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=str(e),
                    completed_at=utc_now(),
                )
