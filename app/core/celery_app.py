import asyncio
import logging
import os

from celery import Celery

from app.config import get_settings
from app.services.db_service import DatabaseService
from app.services.qdrant import DocumentChunksCollection

logger = logging.getLogger(__name__)
settings = get_settings()

broker_url = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
result_backend = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

celery_app = Celery(
    "doc_nexus",
    broker=broker_url,
    backend=result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
)


@celery_app.task(name="tasks.process_document_job", bind=True)
def process_document_job_celery(self, job_id: str):
    """
    Celery task wrapper to execute document ingestion worker asynchronously.
    Runs under system_rls_context() for tenant authorization in background jobs.
    """
    from app.api.dependencies import get_embedding_service
    from app.core.rls import system_rls_context
    from app.services.ingest_service import IngestionService

    logger.info("Executing Celery job for job_id: %s", job_id)
    with system_rls_context():
        service = IngestionService(
            embedding_service=get_embedding_service(),
            document_chunks_collection=DocumentChunksCollection(),
            db_service=DatabaseService(),
        )
        return asyncio.run(service.process_job_async(job_id))
