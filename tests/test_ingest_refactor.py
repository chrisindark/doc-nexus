import asyncio
import io
import json
from unittest.mock import patch

import pytest
from fastapi import BackgroundTasks, UploadFile
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.database import Base
from app.schemas.ingest import IngestRequest, TaskTriggerType
from app.services.db_service import DatabaseService
from app.services.embeddings.sentence_transformer import (
    DeterministicMockEmbeddingService,
)
from app.services.ingest_service import IngestionService
from app.services.qdrant import DocumentChunksCollection, QdrantClientService


@pytest.fixture
async def in_memory_db_service():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    db_service = DatabaseService(session_factory=session_factory)
    yield db_service
    await engine.dispose()


@pytest.fixture
def mock_ingest_service(in_memory_db_service):
    mock_embedder = DeterministicMockEmbeddingService(dimension=64)
    mock_client_service = QdrantClientService(client=QdrantClient(":memory:"))
    mock_store = DocumentChunksCollection(
        client_service=mock_client_service,
        collection_name="test_refactor_col",
        dimension=64,
    )
    service = IngestionService(
        db_service=in_memory_db_service,
        embedding_service=mock_embedder,
        document_chunks_collection=mock_store,
    )
    return service


@pytest.mark.asyncio
async def test_database_service_generic_session(in_memory_db_service):
    async with in_memory_db_service.session() as session:
        assert session is not None
        assert isinstance(session, AsyncSession)


@pytest.mark.asyncio
async def test_ingestion_service_table_crud(mock_ingest_service):
    job = await mock_ingest_service.create_document_and_job(
        tenant_id="tenant_123",
        product_id="prod_123",
        filename="test.txt",
        content_type="text/plain",
        file_bytes=b"Sample file content for CRUD testing",
        subject="testing",
        custom_metadata={"key": "value"},
    )
    assert job.id is not None
    assert job.status == "pending"

    # Fetch job
    fetched_job = await mock_ingest_service.get_job(job.id, tenant_id="tenant_123")
    assert fetched_job is not None
    assert fetched_job.id == job.id

    # Fetch document
    fetched_doc = await mock_ingest_service.get_document(
        fetched_job.document_id, tenant_id="tenant_123"
    )
    assert fetched_doc is not None
    assert fetched_doc.filename == "test.txt"

    # Update status
    await mock_ingest_service.update_job_status(
        job_id=job.id,
        status="completed",
        chunks_created=5,
    )
    updated_job = await mock_ingest_service.get_job(job.id)
    assert updated_job.status == "completed"
    assert updated_job.chunks_created == 5


@pytest.mark.asyncio
async def test_ingest_request_schema_metadata_parsing():
    mock_upload = UploadFile(file=io.BytesIO(b"dummy"), filename="dummy.txt")
    # Valid metadata
    req = IngestRequest(
        file=mock_upload,
        product_id="prod_1",
        subject="sub",
        metadata=json.dumps({"env": "test", "priority": 1}),
    )
    meta = req.parse_metadata()
    assert meta == {"env": "test", "priority": 1}

    # None metadata
    req_empty = IngestRequest(file=mock_upload, metadata=None)
    assert req_empty.parse_metadata() is None

    # Invalid metadata
    req_invalid = IngestRequest(file=mock_upload, metadata="not a json")
    with pytest.raises(ValueError, match="Invalid metadata JSON"):
        req_invalid.parse_metadata()


@pytest.mark.asyncio
async def test_service_trigger_background_task(mock_ingest_service):
    background_tasks = BackgroundTasks()

    job = await mock_ingest_service.ingest_document(
        tenant_id="tenant_alpha",
        product_id="prod_alpha",
        filename="notes.md",
        content_type="text/markdown",
        file_bytes=b"# Notes\nImportant architecture notes.",
        background_tasks=background_tasks,
        trigger_type=TaskTriggerType.BACKGROUND,
    )

    assert job.id is not None
    # Verify task was enqueued to BackgroundTasks
    assert len(background_tasks.tasks) == 1
    # Run the background task
    await background_tasks()

    # Verify job is completed in DB
    completed_job = await mock_ingest_service.get_job(job.id)
    assert completed_job.status == "completed"
    assert completed_job.chunks_created > 0


@pytest.mark.asyncio
async def test_service_trigger_async_task(mock_ingest_service):
    job = await mock_ingest_service.ingest_document(
        tenant_id="tenant_beta",
        product_id="prod_beta",
        filename="async_doc.txt",
        content_type="text/plain",
        file_bytes=b"Content processed via native asyncio task.",
        trigger_type=TaskTriggerType.ASYNC,
    )

    assert job.id is not None
    # Wait for the async task to finish processing
    for _ in range(10):
        fetched = await mock_ingest_service.get_job(job.id)
        if fetched.status == "completed":
            break
        await asyncio.sleep(0.05)

    final_job = await mock_ingest_service.get_job(job.id)
    assert final_job.status == "completed"


@pytest.mark.asyncio
async def test_service_trigger_celery_task(mock_ingest_service):
    with patch("app.core.celery_app.process_document_job_celery.delay") as mock_delay:
        job = await mock_ingest_service.ingest_document(
            tenant_id="tenant_gamma",
            product_id="prod_gamma",
            filename="celery_doc.txt",
            content_type="text/plain",
            file_bytes=b"Content queued via Celery.",
            trigger_type=TaskTriggerType.CELERY,
        )

        assert job.id is not None
        mock_delay.assert_called_once_with(job.id)
